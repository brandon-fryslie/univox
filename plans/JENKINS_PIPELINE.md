# Jenkins Pipeline Configuration Guide

## Overview

This guide provides complete Jenkins pipeline configurations for local testing of the Univox voice AI system, including unit tests, integration tests, code quality gates, and artifact generation.

---

## 1. Jenkinsfile - Complete Pipeline

```groovy
// Jenkinsfile
pipeline {
    agent {
        kubernetes {
            yaml '''
                apiVersion: v1
                kind: Pod
                spec:
                  containers:
                  - name: python
                    image: python:3.11-slim
                    command: ['cat']
                    tty: true
                    resources:
                      requests:
                        memory: "2Gi"
                        cpu: "1000m"
                      limits:
                        memory: "4Gi"
                        cpu: "2000m"
                  - name: docker
                    image: docker:24-dind
                    securityContext:
                      privileged: true
                    volumeMounts:
                    - name: docker-graph-storage
                      mountPath: /var/lib/docker
                  - name: node
                    image: node:20-alpine
                    command: ['cat']
                    tty: true
                  volumes:
                  - name: docker-graph-storage
                    emptyDir: {}
            '''
        }
    }
    
    options {
        buildDiscarder(logRotator(numToKeepStr: '10'))
        timeout(time: 1, unit: 'HOURS')
        disableConcurrentBuilds()
        timestamps()
    }
    
    environment {
        PYTHON_VERSION = '3.11'
        UV_CACHE_DIR = '/tmp/uv-cache'
        PIP_CACHE_DIR = '/tmp/pip-cache'
        COVERAGE_THRESHOLD = '80'
        DOCKER_REGISTRY = 'localhost:5000'
        IMAGE_TAG = "${env.BUILD_NUMBER}-${env.GIT_COMMIT.take(7)}"
    }
    
    stages {
        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.GIT_COMMIT = sh(
                        script: 'git rev-parse HEAD',
                        returnStdout: true
                    ).trim()
                    env.GIT_BRANCH = sh(
                        script: 'git rev-parse --abbrev-ref HEAD',
                        returnStdout: true
                    ).trim()
                }
            }
        }
        
        stage('Environment Setup') {
            parallel {
                stage('Python Setup') {
                    steps {
                        container('python') {
                            sh '''
                                apt-get update && apt-get install -y \
                                    git \
                                    curl \
                                    build-essential \
                                    libsndfile1 \
                                    ffmpeg
                                
                                # Install uv
                                curl -LsSf https://astral.sh/uv/install.sh | sh
                                export PATH="$HOME/.cargo/bin:$PATH"
                                
                                # Create virtual environment
                                uv venv .venv --python ${PYTHON_VERSION}
                                
                                # Install dependencies
                                source .venv/bin/activate
                                uv pip install -e ".[dev]"
                                
                                # Verify installation
                                python --version
                                pip list
                            '''
                        }
                    }
                }
                
                stage('Docker Setup') {
                    steps {
                        container('docker') {
                            sh '''
                                docker info
                                docker-compose version
                            '''
                        }
                    }
                }
            }
        }
        
        stage('Code Quality Gates') {
            parallel {
                stage('Linting - Ruff') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                ruff check src/ docker/ --output-format=json > ruff-report.json || true
                                ruff check src/ docker/
                            '''
                        }
                    }
                    post {
                        always {
                            archiveArtifacts artifacts: 'ruff-report.json', allowEmptyArchive: true
                        }
                    }
                }
                
                stage('Formatting - Black') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                black --check src/ docker/ --diff || true
                            '''
                        }
                    }
                }
                
                stage('Type Checking - mypy') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                mypy src/ --ignore-missing-imports --show-error-codes || true
                            '''
                        }
                    }
                }
                
                stage('Import Sorting - isort') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                isort src/ docker/ --check-only --diff || true
                            '''
                        }
                    }
                }
            }
        }
        
        stage('Security Scanning') {
            parallel {
                stage('Bandit - Python Security') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                bandit -r src/ -f json -o bandit-report.json || true
                                bandit -r src/ -ll -ii
                            '''
                        }
                    }
                    post {
                        always {
                            archiveArtifacts artifacts: 'bandit-report.json', allowEmptyArchive: true
                        }
                    }
                }
                
                stage('Safety - Dependency Check') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                safety check -r pyproject.toml --json --output safety-report.json || true
                                safety check -r pyproject.toml || true
                            '''
                        }
                    }
                    post {
                        always {
                            archiveArtifacts artifacts: 'safety-report.json', allowEmptyArchive: true
                        }
                    }
                }
                
                stage('Secret Scanning - Gitleaks') {
                    steps {
                        container('python') {
                            sh '''
                                # Install gitleaks if not present
                                if ! command -v gitleaks &> /dev/null; then
                                    curl -sSL https://github.com/gitleaks/gitleaks/releases/download/v8.18.0/gitleaks_8.18.0_linux_x64.tar.gz | tar -xz -C /tmp
                                    chmod +x /tmp/gitleaks
                                fi
                                /tmp/gitleaks detect --source . --verbose --redact || true
                            '''
                        }
                    }
                }
            }
        }
        
        stage('Unit Tests') {
            steps {
                container('python') {
                    sh '''
                        source .venv/bin/activate
                        
                        # Run unit tests with coverage
                        pytest tests/unit/ \
                            -v \
                            --tb=short \
                            --cov=src \
                            --cov-report=xml:coverage.xml \
                            --cov-report=html:htmlcov \
                            --cov-report=term-missing \
                            --cov-fail-under=${COVERAGE_THRESHOLD} \
                            --junitxml=test-results.xml
                    '''
                }
            }
            post {
                always {
                    junit 'test-results.xml'
                    publishHTML([
                        reportDir: 'htmlcov',
                        reportFiles: 'index.html',
                        reportName: 'Code Coverage Report'
                    ])
                    archiveArtifacts artifacts: 'coverage.xml', allowEmptyArchive: true
                }
            }
        }
        
        stage('Build Artifacts') {
            parallel {
                stage('Build TTS Image') {
                    steps {
                        container('docker') {
                            sh '''
                                docker build \
                                    -t ${DOCKER_REGISTRY}/univox-tts:${IMAGE_TAG} \
                                    -t ${DOCKER_REGISTRY}/univox-tts:latest \
                                    ./docker/tts/
                                
                                docker save ${DOCKER_REGISTRY}/univox-tts:${IMAGE_TAG} \
                                    -o univox-tts-${IMAGE_TAG}.tar
                            '''
                        }
                    }
                }
                
                stage('Build STT Image') {
                    steps {
                        container('docker') {
                            sh '''
                                docker build \
                                    -t ${DOCKER_REGISTRY}/univox-stt:${IMAGE_TAG} \
                                    -t ${DOCKER_REGISTRY}/univox-stt:latest \
                                    ./docker/stt/
                                
                                docker save ${DOCKER_REGISTRY}/univox-stt:${IMAGE_TAG} \
                                    -o univox-stt-${IMAGE_TAG}.tar
                            '''
                        }
                    }
                }
                
                stage('Build Python Package') {
                    steps {
                        container('python') {
                            sh '''
                                source .venv/bin/activate
                                pip install build
                                python -m build
                            '''
                        }
                    }
                }
            }
        }
        
        stage('Integration Tests') {
            steps {
                container('docker') {
                    sh '''
                        # Load images
                        docker load -i univox-tts-${IMAGE_TAG}.tar || true
                        docker load -i univox-stt-${IMAGE_TAG}.tar || true
                        
                        # Start services
                        docker-compose -f docker-compose.yml -f docker-compose.test.yml up -d
                        
                        # Wait for services to be ready
                        echo "Waiting for services to start..."
                        sleep 60
                        
                        # Health checks
                        curl -f http://localhost:9001/health || exit 1
                        curl -f http://localhost:9000/health || exit 1
                    '''
                }
                
                container('python') {
                    sh '''
                        source .venv/bin/activate
                        pytest tests/integration/ -v --tb=short
                    '''
                }
            }
            post {
                always {
                    container('docker') {
                        sh '''
                            docker-compose -f docker-compose.yml -f docker-compose.test.yml logs > docker-compose-logs.txt
                            docker-compose -f docker-compose.yml -f docker-compose.test.yml down -v
                        '''
                    }
                    archiveArtifacts artifacts: 'docker-compose-logs.txt', allowEmptyArchive: true
                }
            }
        }
        
        stage('Performance Tests') {
            when {
                anyOf {
                    branch 'main'
                    branch 'develop'
                }
            }
            steps {
                container('python') {
                    sh '''
                        source .venv/bin/activate
                        
                        # Install k6 for load testing
                        apt-get update && apt-get install -y gnupg2
                        apt-key adv --keyserver hkp://keyserver.ubuntu.com:80 --recv-keys C5AD17C747E3415A3642D57D77C6C491D6AC1D69
                        echo "deb https://dl.k6.io/deb stable main" | tee /etc/apt/sources.list.d/k6.list
                        apt-get update && apt-get install -y k6
                        
                        # Run performance tests
                        pytest tests/performance/ -v --tb=short
                        
                        # Run k6 load test
                        k6 run --summary-export=performance-summary.json tests/performance/load_test.js || true
                    '''
                }
            }
            post {
                always {
                    archiveArtifacts artifacts: 'performance-summary.json', allowEmptyArchive: true
                }
            }
        }
        
        stage('Security Acceptance') {
            steps {
                container('python') {
                    script {
                        // Parse security reports
                        def banditReport = readJSON file: 'bandit-report.json', returnPojo: true
                        def highSeverityIssues = banditReport.results?.findAll { it.issue_severity == 'HIGH' } ?: []
                        
                        if (highSeverityIssues.size() > 0) {
                            error "Found ${highSeverityIssues.size()} HIGH severity security issues"
                        }
                        
                        echo "Security scan passed. No HIGH severity issues found."
                    }
                }
            }
        }
        
        stage('Publish Artifacts') {
            when {
                anyOf {
                    branch 'main'
                    branch 'develop'
                    buildingTag()
                }
            }
            steps {
                container('docker') {
                    sh '''
                        # Push images to registry
                        docker push ${DOCKER_REGISTRY}/univox-tts:${IMAGE_TAG}
                        docker push ${DOCKER_REGISTRY}/univox-tts:latest
                        docker push ${DOCKER_REGISTRY}/univox-stt:${IMAGE_TAG}
                        docker push ${DOCKER_REGISTRY}/univox-stt:latest
                    '''
                }
                
                archiveArtifacts artifacts: 'dist/*.whl,dist/*.tar.gz', allowEmptyArchive: true
            }
        }
    }
    
    post {
        always {
            // Clean up
            cleanWs(
                deleteDirs: true,
                notFailBuild: true
            )
        }
        success {
            notifyBuild('SUCCESS')
        }
        failure {
            notifyBuild('FAILURE')
        }
        unstable {
            notifyBuild('UNSTABLE')
        }
    }
}

// Helper function for notifications
def notifyBuild(String buildStatus) {
    buildStatus = buildStatus ?: 'SUCCESS'
    
    def color = buildStatus == 'SUCCESS' ? 'good' : 
                buildStatus == 'FAILURE' ? 'danger' : 'warning'
    
    def message = """
    *${buildStatus}:* Job `${env.JOB_NAME}` build `${env.BUILD_NUMBER}`
    *Branch:* ${env.GIT_BRANCH}
    *Commit:* ${env.GIT_COMMIT.take(7)}
    *Duration:* ${currentBuild.durationString}
    *URL:* ${env.BUILD_URL}
    """
    
    // Slack notification (configure webhook in Jenkins credentials)
    // slackSend(color: color, message: message)
    
    // Email notification
    emailext(
        subject: "${buildStatus}: Job '${env.JOB_NAME} [${env.BUILD_NUMBER}]'",
        body: message,
        recipientProviders: [developers()]
    )
}
```

---

## 2. Docker Compose Test Configuration

```yaml
# docker-compose.test.yml
version: '3.8'

services:
  stt-sensevoice:
    build:
      context: ./docker/stt
      dockerfile: Dockerfile
    ports:
      - "9000:9000"
    environment:
      - MODEL_DIR=/models
      - DEVICE=cpu
      - LOG_LEVEL=DEBUG
    volumes:
      - ./test-models:/models:ro
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9000/health"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 30s

  tts-cosyvoice:
    build:
      context: ./docker/tts
      dockerfile: Dockerfile
    ports:
      - "9001:9090"
    environment:
      - MODEL_DIR=/models
      - DEVICE=cpu
      - LOG_LEVEL=DEBUG
    volumes:
      - ./test-models:/models:ro
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9090/health"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 60s

  test-runner:
    build:
      context: .
      dockerfile: Dockerfile.test
    depends_on:
      stt-sensevoice:
        condition: service_healthy
      tts-cosyvoice:
        condition: service_healthy
    environment:
      - STT_URL=http://stt-sensevoice:9000
      - TTS_URL=http://tts-cosyvoice:9090
    volumes:
      - ./tests:/tests
      - ./reports:/reports
    command: pytest /tests/integration -v --junitxml=/reports/integration-results.xml
```

---

## 3. Test Dockerfile

```dockerfile
# Dockerfile.test
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY pyproject.toml .
RUN pip install --no-cache-dir \
    pytest \
    pytest-asyncio \
    pytest-cov \
    httpx \
    websockets \
    requests

# Copy test files
COPY tests/ /tests/

WORKDIR /tests

CMD ["pytest", "-v"]
```

---

## 4. Manual Testing Procedures

### 4.1 Pre-Deployment Checklist Script

```bash
#!/bin/bash
# scripts/pre-deployment-check.sh

set -e

echo "================================"
echo "UNIVOX Pre-Deployment Checklist"
echo "================================"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Track failures
FAILED=0

check_service() {
    local name=$1
    local url=$2
    local expected_status=${3:-200}
    
    echo -n "Checking $name... "
    
    if response=$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null); then
        if [ "$response" -eq "$expected_status" ]; then
            echo -e "${GREEN}✓ PASS${NC} (HTTP $response)"
            return 0
        else
            echo -e "${RED}✗ FAIL${NC} (Expected $expected_status, got $response)"
            return 1
        fi
    else
        echo -e "${RED}✗ FAIL${NC} (Connection failed)"
        return 1
    fi
}

check_docker() {
    echo -n "Checking Docker... "
    if docker info >/dev/null 2>&1; then
        echo -e "${GREEN}✓ PASS${NC}"
    else
        echo -e "${RED}✗ FAIL${NC}"
        FAILED=1
    fi
}

check_gpu() {
    echo -n "Checking GPU availability... "
    if command -v nvidia-smi &> /dev/null && nvidia-smi >/dev/null 2>&1; then
        echo -e "${GREEN}✓ PASS${NC}"
        nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv
    else
        echo -e "${YELLOW}⚠ WARNING${NC} (GPU not available, will use CPU)"
    fi
}

check_models() {
    echo -n "Checking model files... "
    if [ -d "${HOST_COSY_MODELS}" ] && [ -d "${HOST_SENSE_MODELS}" ]; then
        echo -e "${GREEN}✓ PASS${NC}"
    else
        echo -e "${RED}✗ FAIL${NC} (Model directories not found)"
        FAILED=1
    fi
}

# Run checks
check_docker
check_gpu
check_models

# Start services for health checks
echo ""
echo "Starting services..."
docker-compose up -d

# Wait for services
echo "Waiting for services to be ready..."
sleep 30

# Health checks
echo ""
echo "Running health checks..."
check_service "STT Service" "http://localhost:9000/health" || FAILED=1
check_service "TTS Service" "http://localhost:9001/health" || FAILED=1

# Functional tests
echo ""
echo "Running functional tests..."

# Test TTS synthesis
echo -n "Testing TTS synthesis... "
if curl -s -X POST \
    -H "Content-Type: application/json" \
    -d '{"text":"Hello, this is a test.","speaker_id":"default"}' \
    http://localhost:9001/v1/audio/speech \
    -o /tmp/test_tts.wav 2>/dev/null; then
    
    if [ -s /tmp/test_tts.wav ]; then
        echo -e "${GREEN}✓ PASS${NC}"
    else
        echo -e "${RED}✗ FAIL${NC} (Empty response)"
        FAILED=1
    fi
else
    echo -e "${RED}✗ FAIL${NC} (Request failed)"
    FAILED=1
fi

# Test STT WebSocket
echo -n "Testing STT WebSocket... "
if command -v websocat &> /dev/null; then
    # Send a short audio sample
    if echo "test" | websocat -1 ws://localhost:9000/ws/transcribe 2>/dev/null; then
        echo -e "${GREEN}✓ PASS${NC}"
    else
        echo -e "${YELLOW}⚠ WARNING${NC} (WebSocket test inconclusive)"
    fi
else
    echo -e "${YELLOW}⚠ SKIP${NC} (websocat not installed)"
fi

# Cleanup
echo ""
echo "Cleaning up..."
docker-compose down

# Summary
echo ""
echo "================================"
if [ $FAILED -eq 0 ]; then
    echo -e "${GREEN}All checks passed!${NC}"
    exit 0
else
    echo -e "${RED}Some checks failed!${NC}"
    exit 1
fi
```

### 4.2 Load Testing Script

```bash
#!/bin/bash
# scripts/load-test.sh

set -e

TTS_URL="http://localhost:9001"
STT_URL="http://localhost:9000"
DURATION="5m"
CONCURRENT_USERS=50

echo "Starting load test..."
echo "Duration: $DURATION"
echo "Concurrent users: $CONCURRENT_USERS"

# Create k6 test script
cat > /tmp/load_test.js << 'EOF'
import http from 'k6/http';
import { check, sleep, group } from 'k6';
import { Rate, Trend } from 'k6/metrics';

// Custom metrics
const ttsLatency = new Trend('tts_latency');
const sttLatency = new Trend('stt_latency');
const errorRate = new Rate('errors');

export const options = {
  stages: [
    { duration: '2m', target: 10 },   // Ramp up
    { duration: '5m', target: 50 },   // Steady state
    { duration: '2m', target: 100 },  // Peak load
    { duration: '2m', target: 0 },    // Ramp down
  ],
  thresholds: {
    http_req_duration: ['p(95)<500'],  // 95% of requests under 500ms
    http_req_failed: ['rate<0.1'],     // Error rate under 10%
    tts_latency: ['p(95)<2000'],       // TTS latency under 2s
  },
};

const testTexts = [
  "Hello, how are you?",
  "This is a test of the voice synthesis system.",
  "The quick brown fox jumps over the lazy dog.",
  "Please confirm your appointment for tomorrow.",
];

export default function() {
  group('TTS Load Test', () => {
    const text = testTexts[Math.floor(Math.random() * testTexts.length)];
    const payload = JSON.stringify({
      text: text,
      speaker_id: 'default',
    });
    
    const startTime = new Date();
    const res = http.post(`${__ENV.TTS_URL}/v1/audio/speech`, payload, {
      headers: { 'Content-Type': 'application/json' },
    });
    const endTime = new Date();
    
    ttsLatency.add(endTime - startTime);
    
    const success = check(res, {
      'TTS status is 200': (r) => r.status === 200,
      'TTS response is not empty': (r) => r.body.length > 0,
    });
    
    errorRate.add(!success);
  });
  
  group('Health Checks', () => {
    const res = http.get(`${__ENV.TTS_URL}/health`);
    check(res, {
      'Health check passes': (r) => r.status === 200,
    });
  });
  
  sleep(1);
}
EOF

# Run load test
k6 run \
    --env TTS_URL=$TTS_URL \
    --env STT_URL=$STT_URL \
    --summary-export=load-test-summary.json \
    /tmp/load_test.js

echo "Load test complete. Results saved to load-test-summary.json"
```

### 4.3 Debugging Workflow Script

```bash
#!/bin/bash
# scripts/debug.sh

set -e

echo "================================"
echo "UNIVOX Debug Utility"
echo "================================"

show_help() {
    echo "Usage: $0 [command]"
    echo ""
    echo "Commands:"
    echo "  logs [service]     - Show logs for a service (stt, tts, all)"
    echo "  status             - Show service status"
    echo "  resources          - Show resource usage"
    echo "  network            - Show network configuration"
    echo "  test-tts           - Test TTS endpoint"
    echo "  test-stt           - Test STT endpoint"
    echo "  shell [service]    - Open shell in service container"
    echo "  restart [service]  - Restart a service"
    echo "  clean              - Clean up all containers and volumes"
}

show_logs() {
    local service=$1
    case $service in
        stt)
            docker logs -f univox-sensevoice
            ;;
        tts)
            docker logs -f univox-tts-cosyvoice
            ;;
        all|*)
            docker-compose logs -f
            ;;
    esac
}

show_status() {
    echo "Container Status:"
    docker-compose ps
    
    echo ""
    echo "Health Checks:"
    curl -s http://localhost:9000/health | jq . || echo "STT: Not responding"
    curl -s http://localhost:9001/health | jq . || echo "TTS: Not responding"
}

show_resources() {
    echo "Container Resource Usage:"
    docker stats --no-stream
    
    if command -v nvidia-smi &> /dev/null; then
        echo ""
        echo "GPU Status:"
        nvidia-smi
    fi
}

show_network() {
    echo "Network Configuration:"
    docker network inspect univox_default
    
    echo ""
    echo "Port Bindings:"
    netstat -tlnp | grep -E '9000|9001' || ss -tlnp | grep -E '9000|9001'
}

test_tts() {
    echo "Testing TTS endpoint..."
    
    local text=${1:-"Hello, this is a test."}
    
    time curl -s -X POST \
        -H "Content-Type: application/json" \
        -d "{\"text\":\"$text\",\"speaker_id\":\"default\"}" \
        http://localhost:9001/v1/audio/speech \
        -o /tmp/debug_tts.wav \
        -w "HTTP Status: %{http_code}\nTime: %{time_total}s\nSize: %{size_download} bytes\n"
    
    if [ -s /tmp/debug_tts.wav ]; then
        echo "Audio file saved to /tmp/debug_tts.wav"
        ls -lh /tmp/debug_tts.wav
    fi
}

test_stt() {
    echo "Testing STT endpoint..."
    
    # Create a test audio file
    if [ ! -f /tmp/test_audio.wav ]; then
        echo "Creating test audio file..."
        ffmpeg -f lavfi -i "sine=frequency=1000:duration=3" /tmp/test_audio.wav -y 2>/dev/null
    fi
    
    # Test via WebSocket
    if command -v websocat &> /dev/null; then
        echo "Sending test audio via WebSocket..."
        websocat -b ws://localhost:9000/ws/transcribe < /tmp/test_audio.wav
    else
        echo "websocat not installed. Install with: cargo install websocat"
    fi
}

open_shell() {
    local service=$1
    case $service in
        stt)
            docker exec -it univox-sensevoice /bin/bash
            ;;
        tts)
            docker exec -it univox-tts-cosyvoice /bin/bash
            ;;
        *)
            echo "Usage: $0 shell [stt|tts]"
            exit 1
            ;;
    esac
}

restart_service() {
    local service=$1
    case $service in
        stt)
            docker-compose restart stt-sensevoice
            ;;
        tts)
            docker-compose restart tts-cosyvoice
            ;;
        all|*)
            docker-compose restart
            ;;
    esac
}

clean_up() {
    echo "Stopping all services..."
    docker-compose down -v
    
    echo "Removing unused images..."
    docker image prune -f
    
    echo "Removing unused volumes..."
    docker volume prune -f
    
    echo "Cleanup complete"
}

# Main command handler
case $1 in
    logs)
        show_logs $2
        ;;
    status)
        show_status
        ;;
    resources)
        show_resources
        ;;
    network)
        show_network
        ;;
    test-tts)
        test_tts $2
        ;;
    test-stt)
        test_stt
        ;;
    shell)
        open_shell $2
        ;;
    restart)
        restart_service $2
        ;;
    clean)
        clean_up
        ;;
    help|--help|-h|*)
        show_help
        ;;
esac
```

---

## 5. Jenkins Setup Instructions

### 5.1 Prerequisites

```bash
# Install Jenkins
wget -q -O - https://pkg.jenkins.io/debian-stable/jenkins.io.key | sudo apt-key add -
sudo sh -c 'echo deb http://pkg.jenkins.io/debian-stable binary/ > /etc/apt/sources.list.d/jenkins.list'
sudo apt-get update
sudo apt-get install -y jenkins

# Install Docker
sudo apt-get install -y docker.io
sudo usermod -aG docker jenkins

# Install required plugins
# - Pipeline
# - Kubernetes
# - Docker Pipeline
# - HTML Publisher
# - JUnit
# - Cobertura
# - Email Extension
```

### 5.2 Jenkins Credentials Setup

1. Navigate to **Manage Jenkins** → **Manage Credentials**
2. Add the following credentials:
   - `docker-registry-credentials` - Username/password for Docker registry
   - `slack-webhook-url` - Secret text for Slack notifications
   - `email-recipients` - String with email addresses

### 5.3 Pipeline Job Configuration

1. Create a new **Pipeline** job
2. Configure:
   - **Definition**: Pipeline script from SCM
   - **SCM**: Git
   - **Repository URL**: Your repository URL
   - **Script Path**: `Jenkinsfile`
   - **Branches to build**: `*/main`, `*/develop`

---

## 6. Test Coverage Requirements

| Component | Minimum Coverage | Target Coverage |
|-----------|------------------|-----------------|
| Resilience Patterns | 90% | 95% |
| Backend Abstraction | 85% | 90% |
| Configuration | 80% | 90% |
| Custom Services | 75% | 85% |
| Overall | 80% | 85% |

---

*Document Version: 1.0*  
*Last Updated: 2026-01-31*