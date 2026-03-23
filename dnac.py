import requests
import json

from requests.auth import HTTPBasicAuth

# Sandbox credentials
BASE_URL = "https://10.10.20.85"
USERNAME = "administrator"
PASSWORD = "Cisco1234!"

# Step 1: Get token
auth_response = requests.post(
    f"{BASE_URL}/dna/system/api/v1/auth/token",
    auth=HTTPBasicAuth(USERNAME, PASSWORD),
    verify=False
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
    response = requests.get(f"{BASE_URL}{path}", headers=headers, verify=False)
    data = response.json()
    
    filename = f"{name}.json"
    with open(filename, "w") as f:
        json.dump(data, f, indent=4)
    
    print(f"Saved {filename} — Status: {response.status_code}")
