import os
import requests
import json

from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()
# Credentials come from .env
BASE_URL = os.getenv("DNAC_BASE_URL", "")
USERNAME = os.getenv("DNAC_USERNAME", "")
PASSWORD = os.getenv("DNAC_PASSWORD", "")

# Step 1: Get token
auth_response = requests.post(
    f"{BASE_URL}/dna/system/api/v1/auth/token",
    auth=HTTPBasicAuth(USERNAME, PASSWORD),
    verify=True, timeout=15
)
token = auth_response.json()["Token"]
headers = {"X-Auth-Token": token, "Content-Type": "application/json"}

# Step 2: Define endpoints to explore
endpoints = {
    "network_health": "/dna/intent/api/v1/network-health",
    "device_health": "/dna/intent/api/v1/device-health",
    "client_health": "/dna/intent/api/v1/client-health",
    "issues":        "/dna/intent/api/v1/issues"
}

# Step 3: Hit each endpoint and save to a JSON file
for name, path in endpoints.items():
    response = requests.get(f"{BASE_URL}{path}", headers=headers, verify=True, timeout=15)
    data = response.json()
    
    filename = f"{name}.json"
    with open(filename, "w") as f:
        json.dump(data, f, indent=4)
    
    print(f"Saved {filename} — Status: {response.status_code}")
