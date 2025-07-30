#!/usr/bin/env python3
"""
Example MCP Server for API Log Comparison Tool
Analyzes Spring Boot projects to extract logging patterns with token management.
"""

import asyncio
import json
import re
import logging
from pathlib import Path
from typing import Dict, List, Any
from dataclasses import dataclass
import aiohttp
from aiohttp import web

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@dataclass
class TokenUsage:
    current_tokens: int = 0
    max_tokens: int = 4000
    
    def can_add(self, tokens: int) -> bool:
        return self.current_tokens + tokens <= self.max_tokens
    
    def add_tokens(self, tokens: int):
        self.current_tokens += tokens
    
    def reset(self):
        self.current_tokens = 0

class SpringBootAnalyzer:
    """Analyzes Spring Boot projects for logging patterns"""
    
    def __init__(self):
        self.filter_patterns = {
            'tainting': r'@Component.*?TaintingFilter|class.*?TaintingFilter',
            'security': r'@Component.*?SecurityFilter|class.*?SecurityFilter',
            'logging': r'@Component.*?LoggingFilter|class.*?LoggingFilter'
        }
        
        self.aop_patterns = {
            'execution_time': r'@Around.*?@Timed|@Around.*?LogExecutionTime',
            'method_logging': r'@Before.*?log\.|@After.*?log\.'
        }
    
    async def analyze_project(self, project_path: str, token_limit: int = 4000) -> Dict[str, Any]:
        """Analyze Spring Boot project with token management"""
        token_usage = TokenUsage(max_tokens=token_limit)
        patterns = {
            'request_patterns': [],
            'response_patterns': [],
            'filter_signatures': [],
            'aop_signatures': []
        }
        
        try:
            # Find relevant Java files
            java_files = await self._find_relevant_files(project_path)
            
            # Analyze files with token management
            for file_path in java_files:
                if not token_usage.can_add(500):  # Estimate 500 tokens per file
                    logger.warning(f"Token limit reached, stopping analysis at {file_path}")
                    break
                
                file_patterns = await self._analyze_file(file_path, token_usage)
                self._merge_patterns(patterns, file_patterns)
            
            # Analyze logback configuration
            logback_patterns = await self._analyze_logback_config(project_path, token_usage)
            self._merge_patterns(patterns, logback_patterns)
            
            return {
                'patterns': patterns,
                'token_usage': token_usage.current_tokens,
                'files_analyzed': len(java_files)
            }
            
        except Exception as e:
            logger.error(f"Analysis failed: {e}")
            return {'error': str(e)}
    
    async def _find_relevant_files(self, project_path: str) -> List[str]:
        """Find Java files likely to contain logging patterns"""
        relevant_files = []
        project = Path(project_path)
        
        # Prioritize files likely to have logging patterns
        priority_patterns = [
            '**/controller/**/*.java',
            '**/service/**/*.java',
            '**/filter/**/*.java',
            '**/aspect/**/*.java',
            '**/config/**/*.java'
        ]
        
        for pattern in priority_patterns:
            for file_path in project.glob(pattern):
                relevant_files.append(str(file_path))
        
        # Limit to reasonable number for token management
        return relevant_files[:20]
    
    async def _analyze_file(self, file_path: str, token_usage: TokenUsage) -> Dict[str, Any]:
        """Analyze individual Java file"""
        patterns = {
            'request_patterns': [],
            'response_patterns': [],
            'filter_signatures': [],
            'aop_signatures': []
        }
        
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Estimate tokens (rough approximation)
            estimated_tokens = len(content) // 4
            if not token_usage.can_add(estimated_tokens):
                return patterns
            
            token_usage.add_tokens(estimated_tokens)
            
            # Analyze for filter patterns
            for filter_type, pattern in self.filter_patterns.items():
                matches = re.findall(pattern, content, re.MULTILINE | re.DOTALL)
                if matches:
                    patterns['filter_signatures'].extend([f"{filter_type}: {match}" for match in matches])
            
            # Analyze for AOP patterns
            for aop_type, pattern in self.aop_patterns.items():
                matches = re.findall(pattern, content, re.MULTILINE | re.DOTALL)
                if matches:
                    patterns['aop_signatures'].extend([f"{aop_type}: {match}" for match in matches])
            
            # Look for logging statements that might indicate request/response patterns
            log_patterns = re.findall(r'log\.\w+\([^)]+\)', content)
            for log_pattern in log_patterns:
                if 'request' in log_pattern.lower():
                    patterns['request_patterns'].append(self._extract_log_pattern(log_pattern))
                elif 'response' in log_pattern.lower():
                    patterns['response_patterns'].append(self._extract_log_pattern(log_pattern))
            
            return patterns
            
        except Exception as e:
            logger.warning(f"Could not analyze {file_path}: {e}")
            return patterns
    
    async def _analyze_logback_config(self, project_path: str, token_usage: TokenUsage) -> Dict[str, Any]:
        """Analyze logback configuration files"""
        patterns = {
            'request_patterns': [],
            'response_patterns': [],
            'filter_signatures': [],
            'aop_signatures': []
        }
        
        logback_files = [
            'src/main/resources/logback-spring.xml',
            'src/main/resources/logback.xml',
            'config/logback-spring.xml'
        ]
        
        for logback_file in logback_files:
            file_path = Path(project_path) / logback_file
            if file_path.exists():
                try:
                    with open(file_path, 'r') as f:
                        content = f.read()
                    
                    estimated_tokens = len(content) // 4
                    if token_usage.can_add(estimated_tokens):
                        token_usage.add_tokens(estimated_tokens)
                        
                        # Extract patterns from logback configuration
                        pattern_matches = re.findall(r'<pattern[^>]*>([^<]+)</pattern>', content)
                        for pattern in pattern_matches:
                            # Convert logback pattern to regex-like pattern
                            converted = self._convert_logback_pattern(pattern)
                            patterns['request_patterns'].append(converted)
                
                except Exception as e:
                    logger.warning(f"Could not analyze logback config {file_path}: {e}")
        
        return patterns
    
    def _extract_log_pattern(self, log_statement: str) -> str:
        """Extract logging pattern from log statement"""
        # Simple extraction - in practice, this would be more sophisticated
        if '"' in log_statement:
            pattern_match = re.search(r'"([^"]+)"', log_statement)
            if pattern_match:
                return pattern_match.group(1)
        
        return log_statement
    
    def _convert_logback_pattern(self, logback_pattern: str) -> str:
        """Convert logback pattern to regex pattern"""
        # Convert common logback patterns to regex
        conversions = {
            '%d{yyyy-MM-dd HH:mm:ss.SSS}': r'\\d{4}-\\d{2}-\\d{2}\\s+\\d{2}:\\d{2}:\\d{2}\\.\\d{3}',
            '%thread': r'\\w+',
            '%level': r'\\w+',
            '%logger{36}': r'[\\w\\.]+',
            '%msg': r'.*',
            '%n': r'\\n?'
        }
        
        regex_pattern = logback_pattern
        for logback_part, regex_part in conversions.items():
            regex_pattern = regex_pattern.replace(logback_part, regex_part)
        
        return regex_pattern
    
    def _merge_patterns(self, target: Dict[str, Any], source: Dict[str, Any]):
        """Merge patterns from source into target"""
        for key, value in source.items():
            if key in target and isinstance(target[key], list):
                target[key].extend(value)

class MCPServer:
    """MCP Server for Spring Boot project analysis"""
    
    def __init__(self):
        self.analyzer = SpringBootAnalyzer()
    
    async def analyze_handler(self, request):
        """Handle project analysis requests"""
        try:
            data = await request.json()
            project_path = data.get('project_path')
            token_limit = data.get('token_limit', 4000)
            
            if not project_path:
                return web.json_response({'error': 'project_path required'}, status=400)
            
            logger.info(f"Analyzing project: {project_path} with token limit: {token_limit}")
            
            result = await self.analyzer.analyze_project(project_path, token_limit)
            
            return web.json_response(result)
            
        except Exception as e:
            logger.error(f"Analysis request failed: {e}")
            return web.json_response({'error': str(e)}, status=500)
    
    async def health_handler(self, request):
        """Health check endpoint"""
        return web.json_response({'status': 'healthy'})
    
    def create_app(self):
        """Create aiohttp application"""
        app = web.Application()
        
        # Add routes
        app.router.add_post('/analyze', self.analyze_handler)
        app.router.add_get('/health', self.health_handler)
        
        # Add CORS middleware
        async def cors_middleware(request, handler):
            response = await handler(request)
            response.headers['Access-Control-Allow-Origin'] = '*'
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
            return response
        
        app.middlewares.append(cors_middleware)
        
        return app

async def main():
    """Start MCP server"""
    server = MCPServer()
    app = server.create_app()
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    site = web.TCPSite(runner, 'localhost', 8080)
    await site.start()
    
    logger.info("MCP Server started on http://localhost:8080")
    logger.info("Endpoints:")
    logger.info("  POST /analyze - Analyze Spring Boot project")
    logger.info("  GET /health - Health check")
    
    try:
        await asyncio.Future()  # Run forever
    except KeyboardInterrupt:
        logger.info("Shutting down MCP server...")
        await runner.cleanup()

if __name__ == "__main__":
    asyncio.run(main())