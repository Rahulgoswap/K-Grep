# API Log Comparison Tool

A comprehensive tool for comparing API request/response logs between two Kubernetes containers using a hybrid pattern matching approach.

## Features

- **Hybrid Pattern Matching**: Combines preset patterns, custom overrides, and optional MCP integration
- **Optional Logback Support**: Configurable logback parsing for Java services, with graceful fallback for non-Java services
- **Multi-Framework Support**: Built-in patterns for Spring Boot, Node.js, Python Flask, Go Gin, and generic Docker containers
- **Request/Response Correlation**: Tracks async logs using request IDs
- **Status Code Prioritization**: Compares 2xx responses first, with configurable additional status codes
- **Token Limit Management**: Efficient MCP integration with chunking and summarization
- **Kubernetes Integration**: Streams logs directly from pods
- **Flexible Configuration**: YAML-based configuration with multiple pattern presets

## Architecture

### Core Components

1. **PatternManager**: Manages logging patterns with hybrid approach
2. **LogbackParser**: Parses logback XML configurations
3. **MCPIntegration**: Handles MCP server integration with token management
4. **KubernetesLogStreamer**: Streams logs from Kubernetes pods
5. **LogParser**: Extracts API calls with request/response correlation
6. **ComparisonEngine**: Compares API calls between pods

### Hybrid Pattern Approach

1. **Preset Patterns**: Pre-configured patterns for common frameworks
   - Spring Boot default logging
   - Logback JSON format
   - Custom microservice patterns

2. **Custom Overrides**: YAML-based pattern customization

3. **MCP Integration**: Advanced analysis for complex Spring Boot projects
   - Token-aware chunking
   - Representative file sampling
   - Pattern summarization

## Installation

```bash
pip install -r requirements.txt
```

## Configuration

### Basic Configuration (`config.yaml`)

```yaml
comparison:
  pods:
    pod1:
      name: "service-a-pod-xyz123"
      namespace: "default"
      container: "service-a"
    pod2:
      name: "service-b-pod-abc456"
      namespace: "default"
      container: "service-b"
  
  apis:
    - endpoint: "/api/v1/users"
      methods: ["GET", "POST"]
    - endpoint: "/api/v1/orders/{id}"
      methods: ["GET", "PUT"]
  
  log_patterns:
    preset: "spring_boot_default"
    
output:
  format: "json"
  file: "api_comparison_results.json"
```

### Advanced Configuration with MCP

```yaml
comparison:
  log_patterns:
    preset: "spring_boot_default"
    custom_overrides:
      request_start: 
        - "Custom pattern for request start"
    
    mcp_integration:
      enabled: true
      server_endpoint: "http://localhost:8080/mcp"
      project_paths:
        pod1: "/path/to/service-a-project"
        pod2: "/path/to/service-b-project"
      token_management:
        max_tokens_per_analysis: 4000
        enable_chunking: true
```

## Usage

### Basic Usage

```bash
python api_log_comparator.py --config config.yaml
```

### Verbose Mode

```bash
python api_log_comparator.py --config config.yaml --verbose
```

## Pattern Presets

### Available Presets

1. **spring_boot_default**: Standard Spring Boot logging patterns (Java)
2. **logback_json**: JSON-formatted logback patterns (Java)
3. **nodejs_express**: Node.js Express application patterns
4. **python_flask**: Python Flask application patterns
5. **go_gin**: Go Gin framework patterns
6. **docker_container**: Generic Docker container log patterns
7. **custom_microservice**: Custom microservice patterns

### Logback Configuration Control

Control logback parsing behavior per service type:

```yaml
comparison:
  log_patterns:
    preset: "nodejs_express"  # Non-Java service
    
    # Logback configuration control
    logback:
      enabled: false          # Disable for non-Java services
      required: false         # Not mandatory
      pod1:
        enabled: false        # Per-pod control
        path: ""
      pod2:
        enabled: false
        path: ""
      fallback_behavior: "ignore"  # Options: "warn", "error", "ignore"
```

#### Configuration Options

- **enabled**: Global logback parsing toggle
- **required**: Make logback parsing mandatory (fails if parsing fails)
- **pod1/pod2.enabled**: Per-pod logback control
- **pod1/pod2.path**: Path to logback configuration file
- **fallback_behavior**: How to handle logback parsing failures
  - `"warn"`: Log warning and continue (default)
  - `"error"`: Log error and continue
  - `"ignore"`: Silent fallback

### Creating Custom Patterns

Add custom patterns to `pattern_presets.yaml`:

```yaml
presets:
  my_custom_preset:
    name: "My Custom Logging"
    patterns:
      request_start:
        - "\\[([\\w-]+)]\\s+REQUEST\\s+(\\w+)\\s+([^\\s]+)"
      request_end:
        - "\\[([\\w-]+)]\\s+RESPONSE\\s+(\\d{3})\\s+in\\s+(\\d+)ms"
      request_id_extractors:
        - "\\[([\\w-]+)]"
```

## MCP Integration

The tool supports MCP (Model Context Protocol) server integration for analyzing complex Spring Boot projects.

### Token Management Features

- **Chunking**: Splits large codebases into manageable chunks
- **Sampling**: Selects representative files for analysis
- **Summarization**: Compresses analysis results
- **Timeout Protection**: Limits analysis duration

### MCP Server Requirements

Your MCP server should:
- Accept file analysis requests
- Return logging pattern definitions
- Support chunked analysis
- Respect token limits

## Output Format

The tool generates JSON output with:

```json
{
  "timestamp": "2024-01-01T12:00:00",
  "configuration": {
    "pods": {...},
    "apis": [...],
    "pattern_preset": "spring_boot_default"
  },
  "summary": {
    "total_pod1_calls": 150,
    "total_pod2_calls": 148,
    "apis_compared": 6
  },
  "results": [
    {
      "endpoint": "/api/v1/users",
      "method": "GET",
      "pod1_calls": [...],
      "pod2_calls": [...],
      "differences": [
        {
          "type": "response_time_difference",
          "pod1_avg_ms": 245.5,
          "pod2_avg_ms": 189.2,
          "difference_ms": 56.3
        }
      ]
    }
  ]
}
```

## Troubleshooting

### Common Issues

1. **No logs collected**: Check pod names and namespaces
2. **Pattern not matching**: Verify preset or add custom overrides
3. **MCP timeout**: Reduce project size or increase timeout
4. **Missing request IDs**: Add request ID patterns to configuration

### Debug Mode

Use `--verbose` flag for detailed logging:

```bash
python api_log_comparator.py --config config.yaml --verbose
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new features
4. Submit a pull request

## License

MIT License - see LICENSE file for details.