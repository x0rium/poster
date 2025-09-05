#!/usr/bin/env python3
"""
Test with realistic mock images that are actually visible and useful.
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


def create_test_image(color, size=(200, 200), text=None):
    """Create a test image with PIL"""
    try:
        from PIL import Image, ImageDraw, ImageFont
        
        # Create image with specified color
        img = Image.new('RGB', size, color=color)
        
        # Add text if provided
        if text:
            draw = ImageDraw.Draw(img)
            try:
                # Try to use a larger font
                font = ImageFont.truetype("Arial.ttf", 20)
            except:
                # Fallback to default font
                font = ImageFont.load_default()
            
            # Calculate text position (center)
            bbox = draw.textbbox((0, 0), text, font=font)
            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]
            
            x = (size[0] - text_width) // 2
            y = (size[1] - text_height) // 2
            
            draw.text((x, y), text, fill='white', font=font)
        
        # Convert to base64
        import io
        img_bytes = io.BytesIO()
        img.save(img_bytes, format='PNG')
        img_bytes.seek(0)
        
        return base64.b64encode(img_bytes.getvalue()).decode('utf-8')
    
    except ImportError:
        print("⚠️  PIL not available, using minimal PNG")
        # Return the same 1x1 PNG as fallback
        return "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChAI9jkWqGAAAAABJRU5ErkJggg=="


class RealisticMockImageTool(ImageGenerateTool):
    """Mock tool that creates realistic test images"""
    
    def _run(self, prompt: str, **kwargs):
        """Generate different colored images based on prompt keywords"""
        try:
            print(f"🎨 Generating realistic test image for: {prompt[:50]}...")
            
            # Choose color and text based on prompt
            prompt_lower = prompt.lower()
            
            if 'tech' in prompt_lower or 'code' in prompt_lower:
                color = '#1e3a8a'  # Blue
                text = 'TECH'
            elif 'data' in prompt_lower or 'abstract' in prompt_lower:
                color = '#7c3aed'  # Purple  
                text = 'DATA'
            elif 'robot' in prompt_lower or 'ai' in prompt_lower:
                color = '#059669'  # Green
                text = 'AI/BOT'
            elif 'collaboration' in prompt_lower or 'human' in prompt_lower:
                color = '#dc2626'  # Red
                text = 'COLLAB'
            else:
                color = '#f59e0b'  # Orange
                text = 'IMAGE'
            
            # Create test image
            image_b64 = create_test_image(color, size=(300, 200), text=text)
            
            # Save the image
            return self._save_image(image_b64, prompt)
            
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
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:17]  # Include microseconds
            safe_prompt = "".join(c for c in prompt[:20] if c.isalnum() or c in (' ', '-', '_')).strip()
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
                "realistic_mock": True
            }
            
        except Exception as e:
            return {
                "success": False,
                "error": f"save_error: {e}",
                "prompt": prompt
            }


def test_realistic_images():
    """Test with realistic mock images"""
    print("🎨 Testing Realistic Mock Image Generation")
    print("=" * 60)
    
    tool = RealisticMockImageTool()
    
    test_prompts = [
        "A minimalist tech illustration showing code",
        "Abstract data visualization with flowing lines", 
        "Robot and human collaboration in workspace",
        "AI assistant helping with creative tasks"
    ]
    
    results = []
    
    for i, prompt in enumerate(test_prompts, 1):
        print(f"\n🎯 Test {i}/{len(test_prompts)}: '{prompt}'")
        
        result = tool._run(prompt)
        results.append(result)
        
        if result.get("success"):
            print(f"✅ Generated: {result['filename']}")
            print(f"📁 Size: {result['size_bytes']} bytes")
            print(f"📍 Path: {result['filepath']}")
        else:
            print(f"❌ Failed: {result.get('error')}")
    
    return results


if __name__ == "__main__":
    # Clean up old test files
    test_dir = "out/test-images"
    if os.path.exists(test_dir):
        old_files = [f for f in os.listdir(test_dir) if f.endswith('.png')]
        for f in old_files:
            os.remove(os.path.join(test_dir, f))
        print(f"🧹 Cleaned up {len(old_files)} old test files")
    
    os.makedirs(test_dir, exist_ok=True)
    
    # Generate realistic test images
    results = test_realistic_images()
    
    # Summary
    print(f"\n📊 SUMMARY")
    print("=" * 40)
    successful = sum(1 for r in results if r.get("success"))
    print(f"✅ Images generated: {successful}/{len(results)}")
    
    # List and verify files
    if os.path.exists(test_dir):
        files = sorted([f for f in os.listdir(test_dir) if f.endswith('.png')])
        print(f"\n📁 Generated files:")
        for file in files:
            filepath = os.path.join(test_dir, file)
            size = os.path.getsize(filepath)
            print(f"  - {file} ({size} bytes)")
        
        # Verify files are valid PNGs
        print(f"\n🔍 File validation:")
        for file in files:
            filepath = os.path.join(test_dir, file)
            # Check PNG signature
            with open(filepath, 'rb') as f:
                header = f.read(8)
            if header == b'\x89PNG\r\n\x1a\n':
                print(f"  ✅ {file}: Valid PNG")
            else:
                print(f"  ❌ {file}: Invalid PNG")
    
    print("\n✨ Realistic image test completed!")
    print(f"🖼️  Open files in {test_dir}/ to view the generated images")