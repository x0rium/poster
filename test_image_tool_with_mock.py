#!/usr/bin/env python3
"""
Test image tool with mock data to demonstrate full functionality.
"""

import os
import sys
import base64
from pathlib import Path
from datetime import datetime

# Add the project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from crew.tools.image_gen import ImageGenerateTool


class MockImageTool(ImageGenerateTool):
    """Mock version that generates test images"""
    
    def _run(self, prompt: str, **kwargs):
        """Override to return mock image data"""
        try:
            print(f"🎨 Mock generating image for: {prompt[:50]}...")
            
            # Create a simple 1x1 PNG image in base64
            # This is a minimal valid PNG (1x1 transparent pixel)
            mock_png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChAI9jkWqGAAAAABJRU5ErkJggg=="
            
            # Simulate API response format
            mock_response = {
                "data": [{
                    "b64_json": mock_png_b64,
                    "url": None
                }]
            }
            
            # Extract image data (simulate the extraction logic)
            image_data = mock_response["data"][0]["b64_json"]
            
            # Save using our save method
            return self._save_image(image_data, prompt)
            
        except Exception as e:
            return {
                "success": False,
                "error": f"mock_error: {e}",
                "prompt": prompt
            }
    
    def _save_image(self, image_data: str, prompt: str):
        """Save to test directory"""
        try:
            # Create test directory
            images_dir = "out/test-images"
            os.makedirs(images_dir, exist_ok=True)
            
            # Generate filename
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_prompt = "".join(c for c in prompt[:30] if c.isalnum() or c in (' ', '-', '_')).strip()
            safe_prompt = safe_prompt.replace(' ', '_').lower()
            filename = f"{timestamp}_{safe_prompt}.png"
            filepath = os.path.join(images_dir, filename)
            
            # Save base64 image data
            image_bytes = base64.b64decode(image_data)
            
            with open(filepath, 'wb') as f:
                f.write(image_bytes)
            
            return {
                "success": True,
                "filepath": filepath,
                "filename": filename,
                "format": "png",
                "size_bytes": len(image_bytes),
                "prompt": prompt,
                "mock": True
            }
            
        except Exception as e:
            return {
                "success": False,
                "error": f"save_error: {e}",
                "prompt": prompt
            }


def test_mock_image_generation():
    """Test with mock image data"""
    print("🎨 Testing Mock Image Generation")
    print("=" * 50)
    
    tool = MockImageTool()
    
    test_prompts = [
        "A minimalist tech illustration",
        "Abstract data visualization", 
        "Robot and human collaboration"
    ]
    
    results = []
    
    for i, prompt in enumerate(test_prompts, 1):
        print(f"\n🎯 Test {i}/{len(test_prompts)}: '{prompt}'")
        
        result = tool._run(prompt)
        results.append(result)
        
        print("📋 Result:")
        for key, value in result.items():
            print(f"  {key}: {value}")
        
        if result.get("success"):
            print("✅ Mock image generated successfully!")
            if "filepath" in result:
                filepath = result["filepath"]
                if os.path.exists(filepath):
                    size = os.path.getsize(filepath)
                    print(f"📁 File saved: {filepath} ({size} bytes)")
                else:
                    print("⚠️  File not found")
        else:
            print(f"❌ Failed: {result.get('error')}")
    
    return results


def test_with_real_image_data():
    """Test with actual image file as mock data"""
    print("\n🖼️  Testing with Real Image Data Simulation")
    print("=" * 50)
    
    # Create a simple colored PNG programmatically
    try:
        from PIL import Image
        
        # Create a small colored image
        img = Image.new('RGB', (100, 100), color='red')
        
        # Save to bytes
        import io
        img_bytes = io.BytesIO()
        img.save(img_bytes, format='PNG')
        img_bytes.seek(0)
        
        # Convert to base64
        img_b64 = base64.b64encode(img_bytes.getvalue()).decode('utf-8')
        
        print(f"📊 Generated {len(img_b64)} chars of base64 PNG data")
        
        tool = MockImageTool()
        result = tool._save_image(img_b64, "Test colored square")
        
        print("📋 Save result:")
        for key, value in result.items():
            print(f"  {key}: {value}")
        
        if result.get("success") and os.path.exists(result["filepath"]):
            print("✅ Real image data test successful!")
        
    except ImportError:
        print("⚠️  PIL not available, skipping real image test")
    except Exception as e:
        print(f"❌ Real image test failed: {e}")


if __name__ == "__main__":
    # Create output directory
    os.makedirs("out/test-images", exist_ok=True)
    
    # Test mock functionality
    results = test_mock_image_generation()
    
    # Test with real image data
    test_with_real_image_data()
    
    # Summary
    print(f"\n📊 SUMMARY")
    print("=" * 30)
    successful = sum(1 for r in results if r.get("success"))
    print(f"✅ Mock tests passed: {successful}/{len(results)}")
    
    # List generated files
    test_dir = "out/test-images"
    if os.path.exists(test_dir):
        files = [f for f in os.listdir(test_dir) if f.endswith('.png')]
        print(f"📁 Generated files:")
        for file in sorted(files):
            filepath = os.path.join(test_dir, file)
            size = os.path.getsize(filepath)
            print(f"  - {file} ({size} bytes)")
    
    print("\n✨ Mock test completed!")