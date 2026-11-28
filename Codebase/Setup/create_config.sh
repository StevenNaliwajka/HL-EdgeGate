#!/bin/bash

# Get absolute path two levels up
TARGET_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/Config"

# Ensure the target config directory exists
mkdir -p "$TARGET_DIR"

# Define the JSON content
read -r -d '' JSON_CONTENT << 'EOF'
[
  {
    "domain": "files.example.com",
    "internal": false,
    "routes": [
      {
        "location": "/",
        "type": "host",
        "target": "/var/www/files.example.com"
      }
    ],
    "enable_ssl": true,
    "cert_plugin": "dns-01",
    "dns_provider": "cloudflare",
    "cert_email": "admin@example.com"
  },
  {
    "domain": "app.example.com",
    "internal": false,
    "routes": [
      {
        "location": "/",
        "type": "proxy",
        "target": "http://localhost:5000"
      },
      {
        "location": "/downloads",
        "type": "host",
        "target": "/var/www/downloads"
      },
      {
        "location": "/old-docs",
        "type": "redirect",
        "target": "https://docs.example.com"
      }
    ],
    "enable_ssl": true,
    "cert_plugin": "http-01",
    "cert_email": "admin@example.com"
  },
  {
    "domain": "api.example.net",
    "internal": true,
    "routes": [
      {
        "location": "/",
        "type": "proxy",
        "target": "http://localhost:5001"
      }
    ],
    "enable_ssl": false
  }
]

EOF

# Write the JSON to the target path
echo "$JSON_CONTENT" > "$TARGET_DIR/sites.json"

echo "Created $TARGET_DIR/sites.json"
