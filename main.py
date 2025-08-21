from typing import List
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request
from PIL import Image
import io
import os
import re
import zipfile
from collections import defaultdict
import base64

app = FastAPI(
    title="Batch Image Collage Maker",
    description="A web service to create horizontal collages from multiple images with automatic filename matching",
    version="1.0.0"
)

# Configure templates
templates = Jinja2Templates(directory="app/templates")

def extract_base_name(filename: str) -> str:
    """Extract base name from filename for matching (removes extensions and common suffixes)"""
    # Remove file extension
    base = os.path.splitext(filename)[0]
    # Remove common suffixes like _1, _2, _a, _b, etc.
    base = re.sub(r'[_\-\s]*[123abc]$', '', base, flags=re.IGNORECASE)
    # Remove trailing numbers and special characters
    base = re.sub(r'[_\-\s]*\d+$', '', base)
    return base.lower().strip()

def find_matching_images(image1_files: List[UploadFile], image2_files: List[UploadFile], image3_files: List[UploadFile]):
    """Group images by their base names for collage creation"""
    
    # Create dictionaries with base names as keys
    image1_dict = {}
    image2_dict = defaultdict(list)
    image3_dict = defaultdict(list)
    
    # Process image1 files (primary images)
    for file in image1_files:
        base_name = extract_base_name(file.filename)
        image1_dict[base_name] = file
    
    # Process image2 files
    for file in image2_files:
        base_name = extract_base_name(file.filename)
        image2_dict[base_name].append(file)
    
    # Process image3 files (optional)
    for file in image3_files:
        base_name = extract_base_name(file.filename)
        image3_dict[base_name].append(file)
    
    # Create collage groups
    collage_groups = []
    
    for base_name, img1 in image1_dict.items():
        # Find matching image2 files
        img2_matches = image2_dict.get(base_name, [])
        img3_matches = image3_dict.get(base_name, [])
        
        if not img2_matches:
            # If no exact match, try partial matching
            for key in image2_dict.keys():
                if base_name in key or key in base_name:
                    img2_matches = image2_dict[key]
                    break
        
        # Create collages for each img2 match
        for img2 in img2_matches:
            collage_files = [img1, img2]
            
            # Add image3 if available
            if img3_matches:
                collage_files.append(img3_matches[0])  # Use first match for image3
            
            collage_name = f"{base_name}_{img2.filename}"
            collage_groups.append({
                'name': collage_name,
                'files': collage_files
            })
    
    return collage_groups

async def create_single_collage(files: List[UploadFile]) -> bytes:
    """Create a single collage from a list of image files"""
    images = []
    
    for file in files:
        # Validate file type
        if not file.content_type or not file.content_type.startswith('image/'):
            raise HTTPException(
                status_code=400,
                detail=f"File {file.filename} is not an image"
            )
        
        # Read image
        content = await file.read()
        img = Image.open(io.BytesIO(content))
        images.append(img)
        # Reset file pointer for potential reuse
        await file.seek(0)
    
    # Calculate dimensions for the collage
    max_height = max(img.height for img in images)
    total_width = sum(img.width * (max_height / img.height) for img in images)
    
    # Create new image with calculated dimensions
    collage = Image.new('RGB', (int(total_width), max_height))
    
    # Paste images horizontally
    current_x = 0
    for img in images:
        # Resize image to match collage height while maintaining aspect ratio
        aspect_ratio = img.width / img.height
        new_width = int(max_height * aspect_ratio)
        resized_img = img.resize((new_width, max_height), Image.Resampling.LANCZOS)
        
        # Paste image
        collage.paste(resized_img, (current_x, 0))
        current_x += new_width
    
    # Save collage to bytes
    img_byte_arr = io.BytesIO()
    collage.save(img_byte_arr, format='PNG')
    img_byte_arr.seek(0)
    
    return img_byte_arr.getvalue()

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Serve the HTML form for image upload."""
    return templates.TemplateResponse("index.html", {"request": request})

@app.post("/create-collages/")
async def create_collages(
    image1_files: List[UploadFile] = File(..., description="Upload Image 1 files"),
    image2_files: List[UploadFile] = File(..., description="Upload Image 2 files"),
    image3_files: List[UploadFile] = File(default=[], description="Upload Image 3 files (optional)")
):
    """Create multiple collages by matching filenames automatically"""
    
    if not image1_files or not image2_files:
        raise HTTPException(
            status_code=400,
            detail="Please upload at least one file in both Image 1 and Image 2 sections"
        )
    
    try:
        # Find matching image groups
        collage_groups = find_matching_images(image1_files, image2_files, image3_files)
        
        if not collage_groups:
            raise HTTPException(
                status_code=400,
                detail="No matching images found. Please ensure filenames have similar base names."
            )
        
        # Create collages
        collages = []
        for group in collage_groups:
            collage_data = await create_single_collage(group['files'])
            collages.append({
                'name': group['name'],
                'data': base64.b64encode(collage_data).decode('utf-8'),
                'filenames': [f.filename for f in group['files']]
            })
        
        return {
            "success": True,
            "total_collages": len(collages),
            "collages": collages
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/create-collages-zip/")
async def create_collages_zip(
    image1_files: List[UploadFile] = File(..., description="Upload Image 1 files"),
    image2_files: List[UploadFile] = File(..., description="Upload Image 2 files"),
    image3_files: List[UploadFile] = File(default=[], description="Upload Image 3 files (optional)")
):
    """Create multiple collages and return as a zip file"""
    
    if not image1_files or not image2_files:
        raise HTTPException(
            status_code=400,
            detail="Please upload at least one file in both Image 1 and Image 2 sections"
        )
    
    try:
        # Find matching image groups
        collage_groups = find_matching_images(image1_files, image2_files, image3_files)
        
        if not collage_groups:
            raise HTTPException(
                status_code=400,
                detail="No matching images found. Please ensure filenames have similar base names."
            )
        
        # Create zip file in memory
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, group in enumerate(collage_groups):
                collage_data = await create_single_collage(group['files'])
                filename = f"collage_{i+1:03d}_{group['name']}.png"
                zip_file.writestr(filename, collage_data)
        
        zip_buffer.seek(0)
        
        return Response(
            content=zip_buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": "attachment; filename=collages.zip"
            }
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))