#!/usr/bin/env python3
"""
API Log Comparison Tool for Kubernetes Containers
Compares API request/response logs between two pods with hybrid pattern matching.
"""

import asyncio
import argparse
import json
import re
import yaml
import sys
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, asdict
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class LogEntry:
    timestamp: str
    request_id: str
    pod_name: str
    log_line: str
    parsed_data: Dict[str, Any]

@dataclass
class APICall:
    request_id: str
    method: str
    endpoint: str
    start_time: str
    end_time: Optional[str] = None
    status_code: Optional[int] = None
    response_time_ms: Optional[int] = None
    pod_name: str = ""
    raw_logs: List[str] = None

@dataclass
class ComparisonResult:
    endpoint: str
    method: str
    pod1_calls: List[APICall]
    pod2_calls: List[APICall]
    differences: List[Dict[str, Any]]

class PatternManager:
    """Manages logging patterns with hybrid approach"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.logback_config = config.get('comparison', {}).get('log_patterns', {}).get('logback', {})
        self.patterns = self._load_patterns()
        self.mcp_enabled = config.get('comparison', {}).get('log_patterns', {}).get('mcp_integration', {}).get('enabled', False)
    
    def _load_patterns(self) -> Dict[str, Any]:
        """Load patterns from presets and custom overrides"""
        preset_file = Path(__file__).parent / "pattern_presets.yaml"
        
        with open(preset_file, 'r') as f:
            presets = yaml.safe_load(f)
        
        preset_name = self.config['comparison']['log_patterns']['preset']
        patterns = presets['presets'][preset_name].copy()
        
        # Apply custom overrides
        overrides = self.config['comparison']['log_patterns'].get('custom_overrides', {})
        for key, value in overrides.items():
            if value:  # Only override if not empty
                patterns['patterns'][key] = value
        
        return patterns
    
    def get_request_patterns(self) -> List[str]:
        return self.patterns['patterns']['request_start']
    
    def get_response_patterns(self) -> List[str]:
        return self.patterns['patterns']['request_end']
    
    def get_request_id_patterns(self) -> List[str]:
        return self.patterns['patterns']['request_id_extractors']
    
    def is_logback_enabled(self, pod_key: str = None) -> bool:
        """Check if logback parsing is enabled globally or for specific pod"""
        global_enabled = self.logback_config.get('enabled', True)
        
        if pod_key and pod_key in self.logback_config:
            pod_config = self.logback_config[pod_key]
            return pod_config.get('enabled', global_enabled)
        
        return global_enabled
    
    def is_logback_required(self) -> bool:
        """Check if logback parsing is required"""
        return self.logback_config.get('required', False)
    
    def get_logback_path(self, pod_key: str) -> Optional[str]:
        """Get logback configuration path for specific pod"""
        if not self.is_logback_enabled(pod_key):
            return None
        
        if pod_key in self.logback_config:
            return self.logback_config[pod_key].get('path')
        
        return None
    
    def get_logback_fallback_behavior(self) -> str:
        """Get fallback behavior when logback parsing fails"""
        return self.logback_config.get('fallback_behavior', 'warn')
    
    def handle_logback_parsing(self, pod_key: str) -> Dict[str, str]:
        """Handle logback parsing with optionality controls"""
        if not self.is_logback_enabled(pod_key):
            logger.debug(f"Logback parsing disabled for {pod_key}")
            return {}
        
        logback_path = self.get_logback_path(pod_key)
        if not logback_path:
            message = f"No logback path configured for {pod_key}"
            if self.is_logback_required():
                logger.error(message)
                raise ValueError(message)
            else:
                logger.warning(message)
                return {}
        
        try:
            patterns = LogbackParser.parse_logback_config(logback_path)
            if not patterns and self.is_logback_required():
                raise ValueError(f"Failed to parse required logback config for {pod_key}")
            
            return patterns
        except Exception as e:
            fallback = self.get_logback_fallback_behavior()
            message = f"Logback parsing failed for {pod_key}: {e}"
            
            if fallback == "error" or self.is_logback_required():
                logger.error(message)
                raise
            elif fallback == "warn":
                logger.warning(message)
            # fallback == "ignore" logs nothing
            
            return {}

class LogbackParser:
    """Parses logback configuration to understand logging patterns"""
    
    @staticmethod
    def parse_logback_config(file_path: str) -> Dict[str, str]:
        """Parse logback XML configuration"""
        try:
            tree = ET.parse(file_path)
            root = tree.getroot()
            
            patterns = {}
            
            # Find appenders and their patterns
            for appender in root.findall('.//appender'):
                encoder = appender.find('.//encoder')
                if encoder is not None:
                    pattern_elem = encoder.find('pattern')
                    if pattern_elem is not None:
                        patterns[appender.get('name', 'default')] = pattern_elem.text
            
            return patterns
        except Exception as e:
            logger.warning(f"Could not parse logback config {file_path}: {e}")
            return {}

class MCPIntegration:
    """Handles MCP server integration with token management"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config.get('comparison', {}).get('log_patterns', {}).get('mcp_integration', {})
        self.token_config = config.get('mcp_config', {}).get('token_limits', {})
        self.enabled = self.config.get('enabled', False)
    
    async def analyze_project_patterns(self, project_path: str) -> Dict[str, Any]:
        """Analyze Spring Boot project for logging patterns with token management"""
        if not self.enabled:
            return {}
        
        try:
            # Sample and chunk project files to stay within token limits
            sampled_files = await self._sample_project_files(project_path)
            
            # Send chunked analysis to MCP server
            patterns = {}
            for chunk in self._chunk_files(sampled_files):
                chunk_patterns = await self._analyze_chunk(chunk)
                patterns.update(chunk_patterns)
            
            return patterns
        except Exception as e:
            logger.error(f"MCP analysis failed: {e}")
            return {}
    
    async def _sample_project_files(self, project_path: str) -> List[str]:
        """Sample representative files from project"""
        max_files = self.token_config.get('max_context_lines', 50) // 10
        
        # Find Java files with logging patterns
        cmd = f"find {project_path} -name '*.java' | grep -E '(Filter|Aspect|Controller|Service)' | head -{max_files}"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        
        return result.stdout.strip().split('\n') if result.stdout else []
    
    def _chunk_files(self, files: List[str]) -> List[List[str]]:
        """Chunk files to respect token limits"""
        chunk_size = self.token_config.get('chunk_size', 1000)
        chunks = []
        current_chunk = []
        current_size = 0
        
        for file_path in files:
            try:
                with open(file_path, 'r') as f:
                    content = f.read()
                    if current_size + len(content) > chunk_size:
                        if current_chunk:
                            chunks.append(current_chunk)
                        current_chunk = [file_path]
                        current_size = len(content)
                    else:
                        current_chunk.append(file_path)
                        current_size += len(content)
            except Exception:
                continue
        
        if current_chunk:
            chunks.append(current_chunk)
        
        return chunks
    
    async def _analyze_chunk(self, files: List[str]) -> Dict[str, Any]:
        """Send chunk to MCP server for analysis"""
        # Placeholder for MCP server communication
        # In real implementation, this would send HTTP request to MCP server
        return {}

class KubernetesLogStreamer:
    """Streams logs from Kubernetes pods"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
    
    async def stream_logs(self, pod_config: Dict[str, str], duration: int = 300) -> List[str]:
        """Stream logs from a Kubernetes pod"""
        pod_name = pod_config['name']
        namespace = pod_config['namespace']
        container = pod_config.get('container', '')
        
        cmd = f"kubectl logs -f {pod_name} -n {namespace}"
        if container:
            cmd += f" -c {container}"
        
        cmd += f" --since={duration}s"
        
        try:
            process = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            logs = []
            start_time = datetime.now()
            
            while (datetime.now() - start_time).seconds < duration:
                try:
                    line = await asyncio.wait_for(process.stdout.readline(), timeout=1.0)
                    if line:
                        logs.append(line.decode().strip())
                    else:
                        break
                except asyncio.TimeoutError:
                    continue
            
            process.terminate()
            return logs
            
        except Exception as e:
            logger.error(f"Failed to stream logs from {pod_name}: {e}")
            return []

class LogParser:
    """Parses logs to extract API calls with request/response correlation"""
    
    def __init__(self, pattern_manager: PatternManager):
        self.pattern_manager = pattern_manager
        self.pending_requests = {}  # request_id -> APICall
    
    def parse_logs(self, logs: List[str], pod_name: str, target_apis: List[Dict]) -> List[APICall]:
        """Parse logs to extract API calls"""
        api_calls = []
        
        for log_line in logs:
            # Extract request ID
            request_id = self._extract_request_id(log_line)
            if not request_id:
                continue
            
            # Check for request start
            request_match = self._match_request_start(log_line, target_apis)
            if request_match:
                method, endpoint = request_match
                api_call = APICall(
                    request_id=request_id,
                    method=method,
                    endpoint=endpoint,
                    start_time=self._extract_timestamp(log_line),
                    pod_name=pod_name,
                    raw_logs=[log_line]
                )
                self.pending_requests[request_id] = api_call
                continue
            
            # Check for request end
            response_match = self._match_request_end(log_line)
            if response_match and request_id in self.pending_requests:
                status_code, response_time = response_match
                api_call = self.pending_requests.pop(request_id)
                api_call.end_time = self._extract_timestamp(log_line)
                api_call.status_code = int(status_code) if status_code else None
                api_call.response_time_ms = int(response_time) if response_time else None
                api_call.raw_logs.append(log_line)
                api_calls.append(api_call)
        
        return api_calls
    
    def _extract_request_id(self, log_line: str) -> Optional[str]:
        """Extract request ID from log line"""
        patterns = self.pattern_manager.get_request_id_patterns()
        
        for pattern in patterns:
            match = re.search(pattern, log_line)
            if match:
                return match.group(1)
        
        return None
    
    def _match_request_start(self, log_line: str, target_apis: List[Dict]) -> Optional[Tuple[str, str]]:
        """Match request start patterns"""
        patterns = self.pattern_manager.get_request_patterns()
        
        for pattern in patterns:
            match = re.search(pattern, log_line)
            if match:
                groups = match.groups()
                if len(groups) >= 2:
                    method = groups[-2]  # Usually second to last
                    endpoint = groups[-1]  # Usually last
                    
                    # Check if this endpoint is in our target APIs
                    for api_config in target_apis:
                        if self._endpoint_matches(endpoint, api_config['endpoint']) and method in api_config['methods']:
                            return method, endpoint
        
        return None
    
    def _match_request_end(self, log_line: str) -> Optional[Tuple[str, str]]:
        """Match request end patterns"""
        patterns = self.pattern_manager.get_response_patterns()
        
        for pattern in patterns:
            match = re.search(pattern, log_line)
            if match:
                groups = match.groups()
                if len(groups) >= 1:
                    status_code = groups[-2] if len(groups) >= 2 else groups[0]
                    response_time = groups[-1] if len(groups) >= 2 else None
                    return status_code, response_time
        
        return None
    
    def _endpoint_matches(self, actual_endpoint: str, target_pattern: str) -> bool:
        """Check if endpoint matches target pattern (supports {id} placeholders)"""
        # Convert {id} patterns to regex
        pattern = target_pattern.replace('{id}', r'[^/]+').replace('{', r'{').replace('}', r'}')
        return bool(re.match(f"^{pattern}$", actual_endpoint))
    
    def _extract_timestamp(self, log_line: str) -> str:
        """Extract timestamp from log line"""
        timestamp_patterns = [
            r'\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3}',
            r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z?'
        ]
        
        for pattern in timestamp_patterns:
            match = re.search(pattern, log_line)
            if match:
                return match.group(0)
        
        return datetime.now().isoformat()

class ComparisonEngine:
    """Compares API calls between pods"""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.status_priority = config['comparison']['status_codes']['priority']
        self.include_status = config['comparison']['status_codes'].get('include', [])
    
    def compare_api_calls(self, pod1_calls: List[APICall], pod2_calls: List[APICall], apis: List[Dict]) -> List[ComparisonResult]:
        """Compare API calls between two pods"""
        results = []
        
        for api_config in apis:
            endpoint = api_config['endpoint']
            
            for method in api_config['methods']:
                # Filter calls for this specific API and method
                pod1_filtered = self._filter_calls(pod1_calls, endpoint, method)
                pod2_filtered = self._filter_calls(pod2_calls, endpoint, method)
                
                differences = self._find_differences(pod1_filtered, pod2_filtered)
                
                result = ComparisonResult(
                    endpoint=endpoint,
                    method=method,
                    pod1_calls=pod1_filtered,
                    pod2_calls=pod2_filtered,
                    differences=differences
                )
                
                results.append(result)
        
        return results
    
    def _filter_calls(self, calls: List[APICall], endpoint: str, method: str) -> List[APICall]:
        """Filter calls by endpoint and method"""
        filtered = []
        
        for call in calls:
            if call.method == method and self._endpoint_matches(call.endpoint, endpoint):
                # Prioritize by status code
                if self._should_include_call(call):
                    filtered.append(call)
        
        # Sort by priority (2xx first, then others)
        return sorted(filtered, key=lambda x: self._get_status_priority(x.status_code))
    
    def _should_include_call(self, call: APICall) -> bool:
        """Check if call should be included based on status code configuration"""
        if not call.status_code:
            return True
        
        status_str = str(call.status_code)
        
        # Check priority status codes first
        for priority in self.status_priority:
            if priority == "2xx" and status_str.startswith('2'):
                return True
            elif priority == "4xx" and status_str.startswith('4'):
                return True
            elif priority == "5xx" and status_str.startswith('5'):
                return True
        
        # Check included status codes
        for include in self.include_status:
            if include == "2xx" and status_str.startswith('2'):
                return True
            elif include == "4xx" and status_str.startswith('4'):
                return True
            elif include == "5xx" and status_str.startswith('5'):
                return True
        
        return False
    
    def _get_status_priority(self, status_code: Optional[int]) -> int:
        """Get priority for sorting (lower number = higher priority)"""
        if not status_code:
            return 999
        
        if str(status_code).startswith('2'):
            return 1
        elif str(status_code).startswith('4'):
            return 2
        elif str(status_code).startswith('5'):
            return 3
        
        return 999
    
    def _endpoint_matches(self, actual_endpoint: str, target_pattern: str) -> bool:
        """Check if endpoint matches target pattern"""
        pattern = target_pattern.replace('{id}', r'[^/]+')
        return bool(re.match(f"^{pattern}$", actual_endpoint))
    
    def _find_differences(self, pod1_calls: List[APICall], pod2_calls: List[APICall]) -> List[Dict[str, Any]]:
        """Find differences between pod calls"""
        differences = []
        
        # Compare response times
        if pod1_calls and pod2_calls:
            pod1_avg_time = sum(call.response_time_ms or 0 for call in pod1_calls) / len(pod1_calls)
            pod2_avg_time = sum(call.response_time_ms or 0 for call in pod2_calls) / len(pod2_calls)
            
            if abs(pod1_avg_time - pod2_avg_time) > 100:  # 100ms threshold
                differences.append({
                    "type": "response_time_difference",
                    "pod1_avg_ms": pod1_avg_time,
                    "pod2_avg_ms": pod2_avg_time,
                    "difference_ms": abs(pod1_avg_time - pod2_avg_time)
                })
        
        # Compare status code distributions
        pod1_status_dist = self._get_status_distribution(pod1_calls)
        pod2_status_dist = self._get_status_distribution(pod2_calls)
        
        if pod1_status_dist != pod2_status_dist:
            differences.append({
                "type": "status_code_distribution",
                "pod1_distribution": pod1_status_dist,
                "pod2_distribution": pod2_status_dist
            })
        
        return differences
    
    def _get_status_distribution(self, calls: List[APICall]) -> Dict[str, int]:
        """Get status code distribution"""
        distribution = {}
        
        for call in calls:
            if call.status_code:
                status_range = f"{str(call.status_code)[0]}xx"
                distribution[status_range] = distribution.get(status_range, 0) + 1
        
        return distribution

class APILogComparator:
    """Main tool class"""
    
    def __init__(self, config_path: str):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self.pattern_manager = PatternManager(self.config)
        self.log_streamer = KubernetesLogStreamer(self.config)
        self.log_parser = LogParser(self.pattern_manager)
        self.comparison_engine = ComparisonEngine(self.config)
        self.mcp_integration = MCPIntegration(self.config)
    
    async def run_comparison(self) -> Dict[str, Any]:
        """Run the complete comparison process"""
        logger.info("Starting API log comparison...")
        
        # Handle logback parsing for each pod based on configuration
        logback_patterns = {}
        for pod_key in ['pod1', 'pod2']:
            try:
                patterns = self.pattern_manager.handle_logback_parsing(pod_key)
                if patterns:
                    logback_patterns[pod_key] = patterns
                    logger.info(f"Successfully parsed logback config for {pod_key}")
                else:
                    logger.info(f"No logback patterns found for {pod_key} (may be disabled or unavailable)")
            except Exception as e:
                logger.error(f"Logback parsing failed for {pod_key}: {e}")
                if self.pattern_manager.is_logback_required():
                    raise
        
        # Initialize MCP patterns if enabled
        if self.mcp_integration.enabled:
            logger.info("Analyzing projects with MCP...")
            mcp_config = self.config['comparison']['log_patterns']['mcp_integration']
            for pod_key, project_path in mcp_config['project_paths'].items():
                patterns = await self.mcp_integration.analyze_project_patterns(project_path)
                # Merge MCP patterns with existing patterns
                # Implementation depends on MCP server response format
        
        # Stream logs from both pods
        timeout = self.config['settings']['timeout_seconds']
        
        logger.info("Streaming logs from pods...")
        pod1_logs, pod2_logs = await asyncio.gather(
            self.log_streamer.stream_logs(self.config['comparison']['pods']['pod1'], timeout),
            self.log_streamer.stream_logs(self.config['comparison']['pods']['pod2'], timeout)
        )
        
        logger.info(f"Collected {len(pod1_logs)} logs from pod1, {len(pod2_logs)} logs from pod2")
        
        # Parse logs to extract API calls
        target_apis = self.config['comparison']['apis']
        
        pod1_calls = self.log_parser.parse_logs(pod1_logs, self.config['comparison']['pods']['pod1']['name'], target_apis)
        pod2_calls = self.log_parser.parse_logs(pod2_logs, self.config['comparison']['pods']['pod2']['name'], target_apis)
        
        logger.info(f"Parsed {len(pod1_calls)} API calls from pod1, {len(pod2_calls)} calls from pod2")
        
        # Compare API calls
        comparison_results = self.comparison_engine.compare_api_calls(pod1_calls, pod2_calls, target_apis)
        
        # Generate output
        output = {
            "timestamp": datetime.now().isoformat(),
            "configuration": {
                "pods": self.config['comparison']['pods'],
                "apis": target_apis,
                "pattern_preset": self.config['comparison']['log_patterns']['preset']
            },
            "summary": {
                "total_pod1_calls": len(pod1_calls),
                "total_pod2_calls": len(pod2_calls),
                "apis_compared": len(comparison_results)
            },
            "results": [asdict(result) for result in comparison_results]
        }
        
        return output
    
    def save_results(self, results: Dict[str, Any]):
        """Save results to JSON file"""
        output_file = self.config['output']['file']
        
        with open(output_file, 'w') as f:
            json.dump(results, f, indent=2, default=str)
        
        logger.info(f"Results saved to {output_file}")

async def main():
    parser = argparse.ArgumentParser(description='API Log Comparison Tool for Kubernetes')
    parser.add_argument('--config', '-c', required=True, help='Path to configuration YAML file')
    parser.add_argument('--verbose', '-v', action='store_true', help='Enable verbose logging')
    
    args = parser.parse_args()
    
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    try:
        comparator = APILogComparator(args.config)
        results = await comparator.run_comparison()
        comparator.save_results(results)
        
        logger.info("Comparison completed successfully!")
        
    except Exception as e:
        logger.error(f"Comparison failed: {e}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())