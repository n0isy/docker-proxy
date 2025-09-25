#!/usr/bin/env python3
"""
Docker Image Proxy Server with disk caching
"""

import os
import hashlib
import json
import time
import threading
from pathlib import Path
from datetime import datetime, timedelta
from flask import Flask, send_file, jsonify, request
import docker
from docker.errors import ImageNotFound, APIError
import logging
import tempfile
import shutil
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration from environment
PORT = int(os.getenv('PORT', '5000'))
HOST = os.getenv('HOST', '0.0.0.0')
CACHE_DIR = Path(os.getenv('CACHE_DIR', './images'))
CACHE_TTL_HOURS = int(os.getenv('CACHE_TTL_HOURS', '24'))
MAX_CACHE_SIZE_GB = int(os.getenv('MAX_CACHE_SIZE_GB', '50'))
DOWNLOAD_TIMEOUT = int(os.getenv('DOWNLOAD_TIMEOUT', '600'))
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO')
WORKERS = int(os.getenv('WORKERS', '4'))
DOCKER_HOST = os.getenv('DOCKER_HOST')
DOCKERHUB_ONLY = os.getenv('DOCKERHUB_ONLY', 'true').lower() == 'true'
AUTH_ENABLED = os.getenv('AUTH_ENABLED', 'false').lower() == 'true'
AUTH_TOKEN = os.getenv('AUTH_TOKEN', '')
RATE_LIMIT = int(os.getenv('RATE_LIMIT', '0'))  # 0 = disabled
ALLOWED_IMAGES = [img.strip() for img in os.getenv('ALLOWED_IMAGES', '').split(',') if img.strip()]
BLOCKED_IMAGES = [img.strip() for img in os.getenv('BLOCKED_IMAGES', '').split(',') if img.strip()]
COMPRESSION_ENABLED = os.getenv('COMPRESSION_ENABLED', 'false').lower() == 'true'

# Logging setup
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL.upper()),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Cache metadata file
CACHE_METADATA_FILE = CACHE_DIR / "cache_metadata.json"

app = Flask(__name__)

# Docker client initialization
if DOCKER_HOST:
    docker_client = docker.DockerClient(base_url=DOCKER_HOST)
else:
    docker_client = docker.from_env()

# Thread lock for cache operations
cache_lock = threading.Lock()

# Rate limiting storage
if RATE_LIMIT > 0:
    from collections import defaultdict, deque
    rate_limit_storage = defaultdict(deque)
    rate_limit_lock = threading.Lock()


class CacheManager:
    """Cache manager for Docker images"""
    
    def __init__(self):
        self.cache_dir = CACHE_DIR
        self.cache_dir.mkdir(exist_ok=True)
        self.metadata = self._load_metadata()
    
    def _load_metadata(self):
        """Load cache metadata"""
        if CACHE_METADATA_FILE.exists():
            try:
                with open(CACHE_METADATA_FILE, 'r') as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                logger.warning("Failed to load cache metadata, starting fresh")
        return {}
    
    def _save_metadata(self):
        """Save cache metadata"""
        try:
            with open(CACHE_METADATA_FILE, 'w') as f:
                json.dump(self.metadata, f, indent=2)
        except IOError as e:
            logger.error(f"Failed to save cache metadata: {e}")
    
    def _get_cache_key(self, image_name):
        """Generate cache key for image"""
        if ':' not in image_name:
            image_name = f"{image_name}:latest"
        return hashlib.sha256(image_name.encode()).hexdigest()
    
    def _get_cache_path(self, cache_key):
        """Get cache file path"""
        return self.cache_dir / f"{cache_key}.tar"
    
    def _is_cache_valid(self, cache_key):
        """Check if cache is valid"""
        if cache_key not in self.metadata:
            return False
        
        cache_info = self.metadata[cache_key]
        cache_time = datetime.fromisoformat(cache_info['timestamp'])
        
        if datetime.now() - cache_time > timedelta(hours=CACHE_TTL_HOURS):
            logger.info(f"Cache expired for {cache_info['image']}")
            return False
        
        cache_path = self._get_cache_path(cache_key)
        if not cache_path.exists():
            logger.warning(f"Cache file missing for {cache_info['image']}")
            return False
        
        return True
    
    def _cleanup_old_cache(self):
        """Remove old cache entries"""
        current_time = datetime.now()
        keys_to_remove = []
        
        for cache_key, info in self.metadata.items():
            cache_time = datetime.fromisoformat(info['timestamp'])
            if current_time - cache_time > timedelta(hours=CACHE_TTL_HOURS * 2):
                keys_to_remove.append(cache_key)
                cache_path = self._get_cache_path(cache_key)
                if cache_path.exists():
                    try:
                        cache_path.unlink()
                        logger.info(f"Removed old cache file: {cache_path}")
                    except OSError as e:
                        logger.error(f"Failed to remove cache file: {e}")
        
        for key in keys_to_remove:
            del self.metadata[key]
        
        if keys_to_remove:
            self._save_metadata()
    
    def _check_cache_size(self):
        """Check and clean cache if size limit exceeded"""
        total_size = sum(
            f.stat().st_size for f in self.cache_dir.glob("*.tar")
        )
        
        max_size_bytes = MAX_CACHE_SIZE_GB * 1024 * 1024 * 1024
        
        if total_size > max_size_bytes:
            logger.warning(f"Cache size ({total_size / 1024 / 1024 / 1024:.2f} GB) exceeds limit")
            
            sorted_items = sorted(
                self.metadata.items(),
                key=lambda x: x[1]['timestamp']
            )
            
            for cache_key, info in sorted_items[:len(sorted_items)//3]:
                cache_path = self._get_cache_path(cache_key)
                if cache_path.exists():
                    try:
                        size = cache_path.stat().st_size
                        cache_path.unlink()
                        total_size -= size
                        del self.metadata[cache_key]
                        logger.info(f"Removed cache for space: {info['image']}")
                    except OSError:
                        pass
                
                if total_size <= max_size_bytes * 0.8:
                    break
            
            self._save_metadata()
    
    def get_cached_image(self, image_name):
        """Get image from cache if available"""
        cache_key = self._get_cache_key(image_name)
        
        with cache_lock:
            if self._is_cache_valid(cache_key):
                cache_path = self._get_cache_path(cache_key)
                logger.info(f"Cache hit for {image_name}")
                
                self.metadata[cache_key]['last_access'] = datetime.now().isoformat()
                self._save_metadata()
                
                return cache_path
        
        return None
    
    def save_to_cache(self, image_name, temp_file_path):
        """Save image to cache"""
        cache_key = self._get_cache_key(image_name)
        cache_path = self._get_cache_path(cache_key)
        
        with cache_lock:
            try:
                shutil.copy2(temp_file_path, cache_path)
                
                self.metadata[cache_key] = {
                    'image': image_name,
                    'timestamp': datetime.now().isoformat(),
                    'last_access': datetime.now().isoformat(),
                    'size': cache_path.stat().st_size
                }
                
                self._save_metadata()
                self._check_cache_size()
                self._cleanup_old_cache()
                
                logger.info(f"Cached image {image_name}")
                return True
                
            except (IOError, OSError) as e:
                logger.error(f"Failed to cache image {image_name}: {e}")
                if cache_path.exists():
                    try:
                        cache_path.unlink()
                    except OSError:
                        pass
                return False


# Initialize cache manager
cache_manager = CacheManager()


def check_auth():
    """Check authentication if enabled"""
    if not AUTH_ENABLED:
        return True
    
    auth_header = request.headers.get('Authorization', '')
    if auth_header.startswith('Bearer '):
        token = auth_header[7:]
        return token == AUTH_TOKEN
    
    return False


def check_rate_limit():
    """Check rate limiting if enabled"""
    if RATE_LIMIT <= 0:
        return True
    
    client_ip = request.remote_addr
    current_time = time.time()
    
    with rate_limit_lock:
        # Clean old entries
        while rate_limit_storage[client_ip] and rate_limit_storage[client_ip][0] < current_time - 60:
            rate_limit_storage[client_ip].popleft()
        
        # Check limit
        if len(rate_limit_storage[client_ip]) >= RATE_LIMIT:
            return False
        
        # Add current request
        rate_limit_storage[client_ip].append(current_time)
        return True


def is_dockerhub_image(image_name):
    """Check if image is from Docker Hub (not private registry)"""
    # Check for private registry patterns
    # Private registries have: domain/ip:port/image or domain.com/image
    
    # Check for IP:port pattern (e.g., 127.0.0.1:5000/image)
    import re
    ip_port_pattern = r'^\d+\.\d+\.\d+\.\d+:\d+/'
    if re.match(ip_port_pattern, image_name):
        return False
    
    # Check for domain:port pattern (e.g., registry.example.com:5000/image)
    # or domain with dots (e.g., gcr.io/project/image)
    parts = image_name.split('/')
    if len(parts) > 1:
        first_part = parts[0]
        # If first part contains dots or colons, it's a registry URL
        if '.' in first_part or ':' in first_part:
            return False
    
    # Check for localhost
    if image_name.startswith('localhost:') or image_name.startswith('localhost/'):
        return False
    
    return True


def is_image_allowed(image_name):
    """Check if image is allowed"""
    # Check if Docker Hub only mode is enabled
    if DOCKERHUB_ONLY and not is_dockerhub_image(image_name):
        return False
    
    # Check blocked list
    if BLOCKED_IMAGES:
        for blocked in BLOCKED_IMAGES:
            if blocked in image_name:
                return False
    
    # Check allowed list
    if ALLOWED_IMAGES:
        for allowed in ALLOWED_IMAGES:
            if allowed in image_name:
                return True
        return False
    
    return True


def pull_and_save_image(image_name, output_path):
    """Pull Docker image and save as tar"""
    try:
        logger.info(f"Pulling image: {image_name}")
        
        try:
            image = docker_client.images.get(image_name)
            logger.info(f"Image {image_name} already exists locally")
        except ImageNotFound:
            logger.info(f"Image {image_name} not found locally, pulling...")
            image = docker_client.images.pull(image_name)
            logger.info(f"Successfully pulled {image_name}")
        
        logger.info(f"Saving image {image_name} to tar...")
        with open(output_path, 'wb') as f:
            for chunk in image.save(named=True):
                f.write(chunk)
        
        logger.info(f"Successfully saved {image_name} to {output_path}")
        return True
        
    except APIError as e:
        logger.error(f"Docker API error for {image_name}: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error pulling {image_name}: {e}")
        return False


@app.before_request
def before_request():
    """Pre-request checks"""
    if not check_auth():
        return jsonify({'error': 'Unauthorized'}), 401
    
    if not check_rate_limit():
        return jsonify({'error': 'Rate limit exceeded'}), 429


@app.route('/')
def index():
    """API information"""
    return jsonify({
        'service': 'Docker Image Proxy',
        'version': '1.0.0',
        'endpoints': {
            '/image/<image_name>': 'Get Docker image as tar archive',
            '/cache/info': 'Get cache information',
            '/cache/clear': 'Clear cache (POST)',
            '/health': 'Health check'
        },
        'examples': [
            '/image/nginx:latest',
            '/image/alpine',
            '/image/python:3.9-slim'
        ]
    })


@app.route('/image/<path:image_name>')
def get_image(image_name):
    """Get Docker image as tar"""
    logger.info(f"Request for image: {image_name}")
    
    if not is_image_allowed(image_name):
        error_msg = f'Image {image_name} is not allowed'
        if DOCKERHUB_ONLY and not is_dockerhub_image(image_name):
            error_msg = 'Private registries are not allowed. Only Docker Hub images are supported'
        return jsonify({
            'error': error_msg,
            'image': image_name
        }), 403
    
    cached_path = cache_manager.get_cached_image(image_name)
    if cached_path:
        return send_file(
            cached_path,
            mimetype='application/x-tar',
            as_attachment=True,
            download_name=f"{image_name.replace('/', '_').replace(':', '_')}.tar"
        )
    
    with tempfile.NamedTemporaryFile(suffix='.tar', delete=False) as tmp_file:
        temp_path = tmp_file.name
    
    try:
        if not pull_and_save_image(image_name, temp_path):
            return jsonify({
                'error': f'Failed to pull image {image_name}',
                'details': 'Check if image name is correct and accessible'
            }), 404
        
        cache_manager.save_to_cache(image_name, temp_path)
        
        return send_file(
            temp_path,
            mimetype='application/x-tar',
            as_attachment=True,
            download_name=f"{image_name.replace('/', '_').replace(':', '_')}.tar"
        )
        
    finally:
        def cleanup():
            time.sleep(1)
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except OSError:
                pass
        
        threading.Thread(target=cleanup, daemon=True).start()


@app.route('/cache/info')
def cache_info():
    """Cache information"""
    total_size = sum(
        f.stat().st_size for f in CACHE_DIR.glob("*.tar")
    )
    
    cache_items = []
    for cache_key, info in cache_manager.metadata.items():
        cache_path = cache_manager._get_cache_path(cache_key)
        if cache_path.exists():
            cache_items.append({
                'image': info['image'],
                'cached_at': info['timestamp'],
                'last_access': info.get('last_access', info['timestamp']),
                'size_mb': cache_path.stat().st_size / 1024 / 1024
            })
    
    return jsonify({
        'cache_dir': str(CACHE_DIR),
        'total_size_gb': total_size / 1024 / 1024 / 1024,
        'max_size_gb': MAX_CACHE_SIZE_GB,
        'ttl_hours': CACHE_TTL_HOURS,
        'items_count': len(cache_items),
        'items': cache_items
    })


@app.route('/cache/clear', methods=['POST'])
def clear_cache():
    """Clear cache"""
    logger.info("Clearing cache...")
    
    with cache_lock:
        for tar_file in CACHE_DIR.glob("*.tar"):
            try:
                tar_file.unlink()
            except OSError as e:
                logger.error(f"Failed to remove {tar_file}: {e}")
        
        cache_manager.metadata = {}
        cache_manager._save_metadata()
    
    logger.info("Cache cleared")
    return jsonify({'message': 'Cache cleared successfully'})


@app.route('/health')
def health():
    """Health check"""
    try:
        docker_client.ping()
        docker_status = 'healthy'
    except Exception as e:
        docker_status = f'unhealthy: {str(e)}'
    
    return jsonify({
        'status': 'healthy' if docker_status == 'healthy' else 'degraded',
        'docker': docker_status,
        'cache_dir_exists': CACHE_DIR.exists(),
        'timestamp': datetime.now().isoformat()
    })


if __name__ == '__main__':
    logger.info("Starting Docker Image Proxy Server...")
    logger.info(f"Cache directory: {CACHE_DIR}")
    logger.info(f"Cache TTL: {CACHE_TTL_HOURS} hours")
    logger.info(f"Max cache size: {MAX_CACHE_SIZE_GB} GB")
    logger.info(f"Docker Hub only mode: {DOCKERHUB_ONLY}")
    if DOCKERHUB_ONLY:
        logger.info("Private registries are blocked")
    
    app.run(
        host=HOST,
        port=PORT,
        threaded=True
    )
