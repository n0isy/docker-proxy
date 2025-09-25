#!/bin/bash
#
# Test script to verify Docker Hub only mode
#

echo "Testing Docker Hub Only Mode"
echo "============================"
echo

# Test allowed Docker Hub images
echo "✅ Testing allowed Docker Hub images:"
echo "-------------------------------------"

echo "1. Testing nginx (should work):"
curl -s -o /dev/null -w "   Status: %{http_code}\n" http://localhost:5000/image/nginx

echo "2. Testing alpine:latest (should work):"
curl -s -o /dev/null -w "   Status: %{http_code}\n" http://localhost:5000/image/alpine:latest

echo "3. Testing library/ubuntu (should work):"
curl -s -o /dev/null -w "   Status: %{http_code}\n" http://localhost:5000/image/library/ubuntu

echo

# Test blocked private registries
echo "❌ Testing blocked private registries:"
echo "--------------------------------------"

echo "1. Testing 127.0.0.1:5000/myimage (should be blocked):"
response=$(curl -s http://localhost:5000/image/127.0.0.1:5000/myimage)
echo "   Response: $response"

echo "2. Testing repo.servebeer.com/image (should be blocked):"
response=$(curl -s http://localhost:5000/image/repo.servebeer.com/image)
echo "   Response: $response"

echo "3. Testing gcr.io/project/image (should be blocked):"
response=$(curl -s http://localhost:5000/image/gcr.io/project/image)
echo "   Response: $response"

echo "4. Testing localhost:5555/test (should be blocked):"
response=$(curl -s http://localhost:5000/image/localhost:5555/test)
echo "   Response: $response"

echo
echo "Test completed!"
echo "If DOCKERHUB_ONLY=true (default), private registries should return 403 errors."
