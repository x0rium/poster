"""
crew.tools.image_gen - Image generation tool via OpenRouter
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Union
import os
import base64
from datetime import datetime

from crew.config.settings import get_logger
from crew.llm.openai_client import generate_image

log = get_logger("poster.tools.image_gen")


class ImageGenerateTool:
    """
    Tool for generating images via OpenRouter using generate_image() function.
    
    Saves generated images to out/images/ directory and returns file paths.
    """
    
    name: str = "image_generate"
    description: str = (
        "Generate an image from a text prompt using AI image generation model. "
        "Saves the image to out/images/ directory and returns the file path."
    )
    
    def _run(self, prompt: str, **kwargs: Any) -> Dict[str, Any]:
        """
        Generate image from prompt and save to disk.
        
        Args:
            prompt: Text description for image generation
            **kwargs: Additional parameters
            
        Returns:
            Dict with success/error status, file path, and metadata
        """
        try:
            log.debug("image_generate: generating image for prompt: %s", prompt[:100])
            
            # Call generate_image function
            result = generate_image(prompt=prompt)
            
            if "error" in result:
                log.error("image_generate: generation failed: %s", result["error"])
                return {
                    "success": False, 
                    "error": result["error"],
                    "prompt": prompt
                }
            
            # Extract image data from result
            image_data = None
            
            if "data" in result and result["data"] and len(result["data"]) > 0:
                # Standard OpenAI format with data array
                first_item = result["data"][0]
                if isinstance(first_item, dict):
                    image_data = first_item.get("url") or first_item.get("b64_json")
                else:
                    image_data = first_item
            elif "image" in result:
                image_data = result["image"]
            else:
                # Try to find image data in response
                for key, value in result.items():
                    if isinstance(value, str) and (value.startswith("data:image/") or len(value) > 1000):
                        image_data = value
                        break
            
            if not image_data:
                log.warning("image_generate: no image data found, creating text fallback")
                # Return text description instead of image
                return {
                    "success": True,
                    "fallback": True,
                    "description": f"Image brief: {prompt}",
                    "prompt": prompt,
                    "note": "Image generation not available, using text description"
                }
            
            # Save image to file
            return self._save_image(image_data, prompt)
            
        except Exception as e:
            log.error("image_generate: unexpected error: %s", str(e), exc_info=True)
            return {
                "success": False,
                "error": f"unexpected_error: {e}",
                "prompt": prompt
            }
    
    def _save_image(self, image_data: str, prompt: str) -> Dict[str, Any]:
        """Save image data to disk and return file info"""
        try:
            # Create images directory if it doesn't exist
            images_dir = "out/images"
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
                # Assume it's already binary or URL
                log.warning("image_generate: unknown image data format, saving as text")
                with open(filepath.replace('.png', '.txt'), 'w') as f:
                    f.write(str(image_data))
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
            
            log.info("image_generate: saved image to %s", filepath)
            
            return {
                "success": True,
                "filepath": filepath,
                "filename": filename,
                "format": "png",
                "size_bytes": len(image_bytes),
                "prompt": prompt
            }
            
        except Exception as e:
            log.error("image_generate: save error: %s", str(e), exc_info=True)
            return {
                "success": False,
                "error": f"save_error: {e}",
                "prompt": prompt
            }


def make_image_generate_tool() -> Any:
    """
    Create ImageGenerateTool compatible with CrewAI BaseTool.
    Returns CrewAI tool if available, otherwise returns tool stub.
    """
    try:
        from crewai.tools import BaseTool
        
        class CrewAIImageTool(BaseTool):
            name: str = "image_generate"
            description: str = (
                "Generate an image from a text prompt using AI. "
                "Input should be a descriptive text prompt. "
                "Returns file path and metadata about the generated image."
            )
            
            def _run(self, prompt: str) -> str:
                tool = ImageGenerateTool()
                result = tool._run(prompt)
                
                if result.get("success"):
                    return f"Image generated successfully: {result['filepath']}"
                else:
                    return f"Image generation failed: {result.get('error', 'unknown_error')}"
        
        return CrewAIImageTool()
        
    except ImportError:
        log.debug("CrewAI not available, returning tool stub")
        return {
            "name": "image_generate",
            "description": "Generate images via OpenRouter (CrewAI not available)",
            "tool": ImageGenerateTool()
        }


__all__ = ["ImageGenerateTool", "make_image_generate_tool"]