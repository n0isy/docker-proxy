# Docker Image Proxy Server

HTTP proxy server for fetching Docker images as tar archives with disk caching.

## Features

- 🚀 Get Docker images via HTTP as tar archives
- 💾 Disk caching in `images/` directory  
- ⏰ Configurable cache TTL
- 🗑️ Automatic old cache cleanup
- 📊 Cache size limits
- 🔒 Thread-safe cache operations
- 🛡️ Docker Hub only mode (blocks private registries)
- 🔑 Optional authentication
- 🚦 Optional rate limiting
- 📝 Comprehensive logging

## Security Note

⚠️ **By default, only Docker Hub images are allowed!**

Private registry URLs are blocked:
- ❌ `repo.servebeer.com/image`
- ❌ `127.0.0.1:5000/image`
- ❌ `gcr.io/project/image`

Only Docker Hub style images work:
- ✅ `nginx`
- ✅ `nginx:latest`
- ✅ `ubuntu:20.04`
- ✅ `python:3.9-slim`

To allow private registries, set `DOCKERHUB_ONLY=false` in `.env`

## Installation

### Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Copy and configure environment
cp .env.example .env
# Edit .env with your settings

# Run server
python docker_proxy.py
```

### Docker Compose

```bash
# Copy environment config
cp .env.example .env

# Start service
docker-compose up -d
```

### System Service (Linux)

```bash
# Run installer as root
sudo ./install.sh
```

## Configuration

All configuration is done through `.env` file:

```env
PORT=5000                    # Server port
HOST=0.0.0.0                # Bind address
CACHE_DIR=./images          # Cache directory
CACHE_TTL_HOURS=24          # Cache lifetime
MAX_CACHE_SIZE_GB=50        # Max cache size
DOWNLOAD_TIMEOUT=600        # Download timeout in seconds
DOCKERHUB_ONLY=true         # Block private registries (security)
LOG_LEVEL=INFO              # Logging level
AUTH_ENABLED=false          # Enable authentication
AUTH_TOKEN=                 # Bearer token for auth
RATE_LIMIT=0                # Requests/minute per IP (0=disabled)
ALLOWED_IMAGES=             # Comma-separated allowed images
BLOCKED_IMAGES=             # Comma-separated blocked images
```

## Usage

### Get Docker Image

```bash
# Download nginx:latest
curl -O http://localhost:5000/image/nginx:latest

# Download alpine 
curl http://localhost:5000/image/alpine -o alpine.tar

# Download specific version
curl http://localhost:5000/image/python:3.9-slim -o python.tar

# Load into Docker
curl http://localhost:5000/image/busybox | docker load
```

### With Authentication

```bash
# If AUTH_ENABLED=true
curl -H "Authorization: Bearer YOUR_TOKEN" \
     http://localhost:5000/image/nginx -o nginx.tar
```

### API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | API information |
| `/image/<image_name>` | GET | Get image as tar |
| `/cache/info` | GET | Cache information |
| `/cache/clear` | POST | Clear cache |
| `/health` | GET | Health check |

### Cache Management

```bash
# View cache info
curl http://localhost:5000/cache/info | jq

# Clear cache
curl -X POST http://localhost:5000/cache/clear

# Health check
curl http://localhost:5000/health
```

## Python Client Example

```python
import requests

# Download image
response = requests.get('http://localhost:5000/image/redis:7')
with open('redis.tar', 'wb') as f:
    f.write(response.content)

# With authentication
headers = {'Authorization': 'Bearer YOUR_TOKEN'}
response = requests.get('http://localhost:5000/image/nginx', headers=headers)

# Get cache info
info = requests.get('http://localhost:5000/cache/info').json()
print(f"Cache size: {info['total_size_gb']:.2f} GB")
```

## Production Deployment

### With Gunicorn

```bash
gunicorn -w 4 -b 0.0.0.0:5000 --timeout 600 docker_proxy:app
```

### With systemd

The installer creates a systemd service:

```bash
systemctl status docker-proxy
systemctl restart docker-proxy
systemctl stop docker-proxy
journalctl -u docker-proxy -f
```

### With Docker

```bash
docker build -t docker-proxy .
docker run -d \
  -p 5000:5000 \
  -v /var/run/docker.sock:/var/run/docker.sock:ro \
  -v ./images:/app/images \
  --env-file .env \
  --name docker-proxy \
  docker-proxy
```

## Security Notes

⚠️ **Important**: This service provides unauthenticated access to Docker images by default.

For production:
1. Enable authentication (`AUTH_ENABLED=true`)
2. Use HTTPS (reverse proxy with nginx/caddy)
3. Configure image filters (`ALLOWED_IMAGES`/`BLOCKED_IMAGES`)
4. Enable rate limiting (`RATE_LIMIT`)
5. Run behind firewall/VPN

## Requirements

- Python 3.8+
- Docker daemon access
- Sufficient disk space for cache

## File Structure

```
/opt/docker-proxy/          # Installation directory
├── docker_proxy.py         # Main application
├── requirements.txt        # Python dependencies  
├── .env                    # Configuration
├── images/                 # Cache directory
│   ├── cache_metadata.json # Cache metadata
│   └── *.tar              # Cached images
└── venv/                  # Python virtual environment
```

## License

MIT
