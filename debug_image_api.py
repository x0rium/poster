#!/usr/bin/env python3
"""
Debug script to see what the image generation API actually returns.
"""

import os
import sys
import json
from pathlib import Path

# Add the project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from crew.llm.openai_client import generate_image
from crew.config.settings import get_logger


def debug_image_api():
    """Debug what the image API actually returns"""
    
    print("🔍 Debug Image Generation API Response")
    print("=" * 50)
    
    test_prompt = "A simple red circle on white background"
    
    print(f"🎯 Testing with: '{test_prompt}'")
    print("⏳ Calling generate_image()...")
    
    # Call the API directly
    result = generate_image(prompt=test_prompt)
    
    print("\n📋 RAW API Response:")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    
    print(f"\n📊 Response type: {type(result)}")
    print(f"📊 Response keys: {list(result.keys()) if isinstance(result, dict) else 'Not a dict'}")
    
    # Check for different possible data structures
    if isinstance(result, dict):
        print("\n🔍 Analyzing response structure:")
        
        if "data" in result:
            print(f"  - 'data' field: {type(result['data'])}")
            if isinstance(result['data'], list) and result['data']:
                print(f"  - 'data[0]': {type(result['data'][0])}")
                if isinstance(result['data'][0], dict):
                    print(f"  - 'data[0]' keys: {list(result['data'][0].keys())}")
        
        if "error" in result:
            print(f"  - Error: {result['error']}")
        
        # Look for any field that might contain image data
        for key, value in result.items():
            if isinstance(value, str) and len(value) > 100:
                print(f"  - '{key}': String with {len(value)} chars (might be image data)")
                print(f"    Preview: {value[:100]}...")


if __name__ == "__main__":
    debug_image_api()