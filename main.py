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
    description="Create horizontal collages from multiple images with automatic filename matching",
    version="1.0.0"
)

# Configure templates
templates = Jinja2Templates(directory="app/templates")


def extract_base_name(filename: str) -> str:
    """Extract base name from filename for matching (removes extensions and common numeric/alpha suffixes)"""
    base = os.path.splitext(filename)[0]
    # Remove numeric or small alpha suffixes like "_1", "-2", "_a"
    base = re.sub(r'[_\-\s]+[0-9a-zA-Z]+$', '', base)
    return base.lower().strip()


def find_matching_images(image1_files: List[UploadFile], image2_files: List[UploadFile], image3_files: List[UploadFile]):
    """Group images by their base names for collage creation"""
    image1_dict = {extract_base_name(f.filename): f for f in image1_files}
    image2_dict = defaultdict(list)
    image3_dict = defaultdict(list)

    for f in image2_files:
        image2_dict[extract_base_name(f.filename)].append(f)

    for f in image3_files:
        image3_dict[extract_base_name(f.filename)].append(f)

    collage_groups = []

    for base_name, img1 in image1_dict.items():
        img2_matches = image2_dict.get(base_name, [])
        img3_matches = image3_dict.get(base_name, [])

        # Try partial matching if no exact match
        if not img2_matches:
            for key in image2_dict.keys():
                if base_name in key or key in base_name:
                    img2_matches = image2_dict[key]
                    break

        for i, img2 in enumerate(img2_matches):
            collage_files = [img1, img2]
            if img3_matches:
                img3_index = min(i, len(img3_matches) - 1)
                collage_files.append(img3_matches[img3_index])
            collage_name = f"{base_name}_set_{i+1}" if len(img2_matches) > 1 else base_name
            collage_groups.append({
                'name': collage_name,
                'files': collage_files,
                'base_name': base_name
            })

    return collage_groups


async def create_single_collage(files: List[UploadFile]) -> bytes:
    """Create a single horizontal collage from a list of images"""
    images = []

    for file in files:
        if not file.content_type or not file.content_type.startswith('image/'):
            raise HTTPException(status_code=400, detail=f"File {file.filename} is not an image")

        content = await file.read()
        img = Image.open(io.BytesIO(content)).convert("RGB")
        images.append(img)
        await file.seek(0)

    max_height = max(img.height for img in images)
    total_width = sum(int(img.width * (max_height / img.height)) for img in images)

    collage = Image.new("RGB", (total_width, max_height))
    current_x = 0
    for img in images:
        new_width = int(max_height * (img.width / img.height))
        resized_img = img.resize((new_width, max_height), Image.Resampling.LANCZOS)
        collage.paste(resized_img, (current_x, 0))
        current_x += new_width

    img_bytes = io.BytesIO()
    collage.save(img_bytes, format="PNG")
    img_bytes.seek(0)
    return img_bytes.getvalue()


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Serve HTML upload form"""
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/create-collages/")
async def create_collages(
    image1_files: List[UploadFile] = File(...),
    image2_files: List[UploadFile] = File(...),
    image3_files: List[UploadFile] = File(default=[])
):
    if not image1_files or not image2_files:
        raise HTTPException(status_code=400, detail="Upload at least one file in Image 1 and Image 2")

    collage_groups = find_matching_images(image1_files, image2_files, image3_files)
    if not collage_groups:
        raise HTTPException(status_code=400, detail="No matching images found")

    collages = []
    for group in collage_groups:
        data = await create_single_collage(group['files'])
        collages.append({
            'name': group['name'],
            'data': base64.b64encode(data).decode('utf-8'),
            'filenames': [f.filename for f in group['files']]
        })

    return {"success": True, "total_collages": len(collages), "collages": collages}


@app.post("/create-collages-zip/")
async def create_collages_zip(
    image1_files: List[UploadFile] = File(...),
    image2_files: List[UploadFile] = File(...),
    image3_files: List[UploadFile] = File(default=[])
):
    if not image1_files or not image2_files:
        raise HTTPException(status_code=400, detail="Upload at least one file in Image 1 and Image 2")

    collage_groups = find_matching_images(image1_files, image2_files, image3_files)
    if not collage_groups:
        raise HTTPException(status_code=400, detail="No matching images found")

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for i, group in enumerate(collage_groups):
            collage_data = await create_single_collage(group['files'])
            filename = f"collage_{i+1:03d}_{group['name']}.png"
            zip_file.writestr(filename, collage_data)

    zip_buffer.seek(0)
    return Response(
        content=zip_buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=collages.zip"}
    )


@app.post("/debug-matching/")
async def debug_matching(
    image1_files: List[UploadFile] = File(...),
    image2_files: List[UploadFile] = File(...),
    image3_files: List[UploadFile] = File(default=[])
):
    """Debug endpoint showing base names and matched groups"""
    mapping1 = {f.filename: extract_base_name(f.filename) for f in image1_files}
    mapping2 = {f.filename: extract_base_name(f.filename) for f in image2_files}
    mapping3 = {f.filename: extract_base_name(f.filename) for f in image3_files}

    collage_groups = find_matching_images(image1_files, image2_files, image3_files)
    groups_info = [{
        "name": g['name'],
        "base_name": g['base_name'],
        "files": [f.filename for f in g['files']]
    } for g in collage_groups]

    return {
        "filename_mappings": {"image1": mapping1, "image2": mapping2, "image3": mapping3},
        "matching_groups": groups_info
    }
