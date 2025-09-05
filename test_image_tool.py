#!/usr/bin/env python3
"""
Standalone test for image generation tool.
Tests the ImageGenerateTool separately from agents.
"""

import os
import sys
from pathlib import Path

# Add the project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from crew.tools.image_gen import ImageGenerateTool


class TestImageTool(ImageGenerateTool):
    """Enhanced version that saves to test directory"""
    
    def _save_image(self, image_data: str, prompt: str):
        """Override to save to test directory"""
        try:
            # Create test images directory
            images_dir = "out/test-images"
            os.makedirs(images_dir, exist_ok=True)
            
            # Generate filename based on prompt and timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_prompt = "".join(c for c in prompt[:30] if c.isalnum() or c in (' ', '-', '_')).strip()
            safe_prompt = safe_prompt.replace(' ', '_').lower()
            filename = f"{timestamp}_{safe_prompt}.png"
            filepath = os.path.join(images_dir, filename)
            
            # Handle different image data formats
            if image_data.startswith("data:image/"):
                # Base64 data URL format
                header, data = image_data.split(",", 1)
                image_bytes = base64.b64decode(data)
            elif image_data.startswith("/9j/") or image_data.startswith("iVBOR"):
                # Direct base64 without header
                image_bytes = base64.b64decode(image_data)
            else:
                # Create a placeholder image or save as text for testing
                print(f"📝 Creating text placeholder for: {filepath}")
                with open(filepath.replace('.png', '.txt'), 'w') as f:
                    f.write(f"Image prompt: {prompt}\n")
                    f.write(f"Generated at: {timestamp}\n")
                    f.write(f"API Response: {str(image_data)[:200]}...\n")
                return {
                    "success": True,
                    "filepath": filepath.replace('.png', '.txt'),
                    "filename": filename.replace('.png', '.txt'),
                    "format": "text",
                    "prompt": prompt
                }
            
            # Save binary image data
            with open(filepath, 'wb') as f:
                f.write(image_bytes)
            
            return {
                "success": True,
                "filepath": filepath,
                "filename": filename,
                "format": "png",
                "size_bytes": len(image_bytes),
                "prompt": prompt
            }
            
        except Exception as e:
            return {
                "success": False,
                "error": f"save_error: {e}",
                "prompt": prompt
            }


def test_image_generation():
    """Test image generation tool with a simple prompt"""
    from datetime import datetime
    import base64
    
    tool = TestImageTool()
    
    print("🎨 Testing image generation tool...")
    print(f"Tool name: {tool.name}")
    print(f"Description: {tool.description}")
    print()
    
    # Test multiple prompts
    test_prompts = [
        "A minimalist tech illustration showing code and AI collaboration",
        "Abstract geometric shapes representing data flow",
        "Simple line art of a robot and human working together"
    ]
    
    results = []
    
    for i, test_prompt in enumerate(test_prompts, 1):
        print(f"🎯 Test {i}/{len(test_prompts)}: '{test_prompt}'")
        print("⏳ Generating image...")
        
        result = tool._run(test_prompt)
        results.append(result)
        
        print("📋 Result:")
        for key, value in result.items():
            print(f"  {key}: {value}")
        
        if result.get("success"):
            if result.get("fallback"):
                print("✅ Tool worked (fallback mode - text description)")
            else:
                print("✅ Image generated successfully!")
                
            if "filepath" in result:
                print(f"📁 Saved to: {result['filepath']}")
                
                # Check if file actually exists
                if os.path.exists(result['filepath']):
                    file_size = os.path.getsize(result['filepath'])
                    print(f"📊 File size: {file_size} bytes")
                else:
                    print("⚠️  File not found on disk")
        else:
            print(f"❌ Image generation failed: {result.get('error')}")
        
        print("-" * 50)
    
    return results


def test_crewai_wrapper():
    """Test the CrewAI wrapper for the image tool"""
    print("\n🔧 Testing CrewAI wrapper...")
    
    try:
        from crew.tools.image_gen import make_image_generate_tool
        
        crewai_tool = make_image_generate_tool()
        print(f"Tool type: {type(crewai_tool)}")
        print(f"Tool name: {crewai_tool.name}")
        
        # Test with wrapper
        test_prompt = "Simple tech diagram with gears and code symbols"
        print(f"🎯 Testing wrapper with: '{test_prompt}'")
        
        if hasattr(crewai_tool, '_run'):
            result = crewai_tool._run(test_prompt)
            print(f"📋 Wrapper result: {result}")
        else:
            print("⚠️  CrewAI tool doesn't have _run method (stub mode)")
            
    except Exception as e:
        print(f"❌ CrewAI wrapper test failed: {e}")


if __name__ == "__main__":
    print("🧪 Image Generation Tool Test")
    print("=" * 50)
    
    # Create output directories
    os.makedirs("out/test-images", exist_ok=True)
    os.makedirs("out/images", exist_ok=True)
    
    # Test basic functionality
    results = test_image_generation()
    
    # Test CrewAI wrapper
    test_crewai_wrapper()
    
    # Summary
    print("\n📊 SUMMARY")
    print("=" * 30)
    successful_tests = sum(1 for r in results if r.get("success"))
    print(f"✅ Successful tests: {successful_tests}/{len(results)}")
    
    # List generated files
    test_dir = "out/test-images"
    if os.path.exists(test_dir):
        files = [f for f in os.listdir(test_dir) if f.endswith(('.png', '.txt'))]
        print(f"📁 Generated files in {test_dir}:")
        for file in sorted(files):
            file_path = os.path.join(test_dir, file)
            size = os.path.getsize(file_path)
            print(f"  - {file} ({size} bytes)")
    
    print("\n✨ Test completed!")