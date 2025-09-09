from io import BytesIO
from fastapi import FastAPI
from fastapi.responses import JSONResponse, FileResponse
import uvicorn
from pydantic import BaseModel
import os
import sys
import json
import requests
from PIL import Image

app = FastAPI()

class Item(BaseModel):
    item: str
    count: int
    additional_info: str | None = None

class Resource(BaseModel):
    position: dict[str, int]  # expects {"x": int, "z": int}
    inputs: list[Item] | None = None
    outputs: list[Item]

TILE_INDEX = {}
RESOURCES: list[Resource] = []



def build_tile_index():
    global TILE_INDEX
    TILE_INDEX = {}
    if not os.path.exists("images"):
        print("Images directory does not exist.", file=sys.stderr)
        return
    
    for file in os.listdir("images"):
        if file.endswith(".png"):
            # Exported image maps from mc mod JourneyMap
            # Example filename: 0_1_x-3072_z-1536.png
            parts = file[:-4].split("_")
            tile_x, tile_z, tl_x, tl_z = int(parts[0]), int(parts[1]), int(parts[2][1:]), int(parts[3][1:])
            # for example, tile_x = 0, tile_z = 1, tl_x = -3072, tl_z = -1536
            # tl_x and tl_z are the actual in-game coordinates of the top-left corner of the tile
            TILE_INDEX[(tile_x, tile_z)] = (file, (tl_x, tl_z))

def save_resources():
    with open("resources.json", "w") as f:
        json.dump([r.dict() for r in RESOURCES], f, indent=4)

def load_resources():
    global RESOURCES
    if os.path.exists("resources.json"):
        with open("resources.json", "r") as f:
            data = json.load(f)
            RESOURCES = [Resource(**r) for r in data]
    else:
        RESOURCES = []


@app.on_event("startup")
async def startup_event():
    build_tile_index()
    load_resources()
    print("Tile index built.")
    print("Resources loaded.")

@app.get("/tile/{x}/{z}")
async def get_tile(x: int, z: int):
    """
    GET /tile/{x}/{z}

    Returns the tile image for the given tile coordinates (x, z).

    Arguments:
        x: int -> Tile x coordinate
        z: int -> Tile z coordinate
    
    Returns:
        FileResponse -> PNG image file if found
        JSONResponse -> 404 if not found
    """
    tile_file = TILE_INDEX.get((x, z))
    if tile_file:
        tile_file = tile_file[0]
        return FileResponse(os.path.join("images", tile_file), media_type="image/png")
    else:
        return JSONResponse(status_code=404, content={"message": "Tile not found"})


@app.get("/tiles")
async def get_tiles():
    """
    GET /tiles

    Returns a JSON object mapping tile coordinates to url and top-left in-game coordinates.

    Example response:
    {
        "0_1": {
            "src": "/tile/0/1",
            "top_left": {
                "x": -3072,
                "z": -1536
            }
        }
        ...
    }
    """
    return JSONResponse(content={f"{k[0]}_{k[1]}": {"src": f"/tile/{k[0]}/{k[1]}", "top_left": {"x": v[1][0], "z": v[1][1]}} for k, v in TILE_INDEX.items()})

@app.get("/resources")
async def get_resources():
    """
    GET /resources

    Returns the list of resources as a JSON array.

    Example response:

    [
        {
            "position": {"x": 100, "z": 200},
            "inputs": [{"item": "emerald", "count": 5}, {"item": "book", "count": 1}],
            "outputs": [{"item": "enchanted_book", "count": 1, "additional_info": "Sharpness V"}]
        },
        {
            "position": {"x": -300, "z": 450},
            "inputs": None,
            "outputs": [{"item": "iron_ingot"}]
        }
    ]

    This would represent two resources:
    1. An enchanted book trade at coordinates (100, 200) requiring 5 emeralds and 1 book, yielding 1 enchanted book with Sharpness V.
    2. An iron ingot farm at coordinates (-300, 450) with no input requirements.
    """
    return JSONResponse(content=[r.dict() for r in RESOURCES])

@app.post("/resources")
async def add_resource(resource: Resource):
    """
    POST /resources
    
    Adds a new resource to the list.

    Body Parameters:
        resource: Resource -> The resource to add.
    Returns:
        JSONResponse -> The added resource with status code 201.
    
    Example request body:

    {
        "position": {"x": 150, "z": -250},
        "inputs": [{"item": "diamond", "count": 3}],
        "outputs": [{"item": "diamond_sword", "count": 1, "additional_info": "Unbreaking III"}]
    }
    """
    RESOURCES.append(resource)
    save_resources()
    return JSONResponse(status_code=201, content=resource.dict())

@app.put("/resources/{resource_id}")
async def update_resource(resource_id: int, resource: Resource):
    """
    PUT /resources/{resource_id}
    
    Updates an existing resource by index.

    Path Parameters:
        resource_id: int -> The index of the resource to update (0-based).
    Body Parameters:
        resource: Resource -> The updated resource data.
    Returns:
        JSONResponse -> The updated resource with status code 200.
        JSONResponse -> 404 if resource not found.
    """
    if 0 <= resource_id < len(RESOURCES):
        RESOURCES[resource_id] = resource
        save_resources()
        return JSONResponse(status_code=200, content=resource.dict())
    else:
        return JSONResponse(status_code=404, content={"message": "Resource not found"})

@app.delete("/resources/{resource_id}")
async def delete_resource(resource_id: int):
    """
    DELETE /resources/{resource_id}
    
    Deletes an existing resource by index.

    Path Parameters:
        resource_id: int -> The index of the resource to delete (0-based).
    Returns:
        JSONResponse -> Success message with status code 200.
        JSONResponse -> 404 if resource not found.
    """
    if 0 <= resource_id < len(RESOURCES):
        deleted_resource = RESOURCES.pop(resource_id)
        save_resources()
        return JSONResponse(status_code=200, content={"message": "Resource deleted successfully", "deleted_resource": deleted_resource.dict()})
    else:
        return JSONResponse(status_code=404, content={"message": "Resource not found"})

@app.get("/search_resources")
async def search_resources(item: str):
    """
    GET /search_resources?item={item}

    Fuzzy search for resources that either produce or consume the specified item.

    Query Parameters:
        item: str -> The item to search for (e.g., "diamond_sword").
    
    Returns:
        JSONResponse -> List of matching resources.
    """

    item = item.lower()
    matches = []
    for res in RESOURCES:
        res_str = json.dumps(res.dict()).lower()
        if item in res_str:
            matches.append(res)
    return JSONResponse(content=[m.dict() for m in matches])


@app.get("/items")
async def get_items():
    """
    GET /items

    Returns a list of all items in Minecraft.

    Example response:
    [
        "emerald",
        "book",
        "enchanted_book",
        "iron_ingot",
        ...
    ]
    """

    with open("./data/items.txt", "r") as f:
        items = [line.strip() for line in f if line.strip()]
    items = [item[:-4] for item in items if item.endswith(".png")]
    return JSONResponse(content=items)

@app.get("/pictograms/{item}")
async def get_pictogram(item: str):
    """
    GET /pictograms/{item}

    Returns the pictogram image for the given item.

    Arguments:
        item: str -> The item name (e.g., "diamond_sword").
    
    Returns:
        FileResponse -> PNG image file if found
        JSONResponse -> 404 if not found
    """
    file_path = os.path.join("data", "item_images", f"{item}.png")
    if os.path.exists(file_path) and os.path.isfile(file_path):
        return FileResponse(file_path, media_type="image/png")
    else:
        url = f"https://raw.githubusercontent.com/InventivetalentDev/minecraft-assets/1.21.8/assets/minecraft/textures/item/{item}.png"
        r = requests.get(url)
        if r.status_code == 200:
            img = Image.open(BytesIO(r.content))
            img.save(file_path)
            return FileResponse(file_path, media_type="image/png")
        else:
            return JSONResponse(status_code=404, content={"message": "Item pictogram not found"})


# CATCH ALL
# THIS NEEDS TO BE THE LAST ROUTE DEFINED
@app.get("/{path:path}")
async def catch_all(path: str):
    if path == "" or path == "/":
        path = "index.html"
    file_path = os.path.join("static", path)
    if os.path.exists(file_path) and os.path.isfile(file_path):
        return FileResponse(file_path)
    else:
        return JSONResponse(status_code=404, content={"message": "File not found"})


if __name__ == "__main__":
    port = 8000
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            print("Invalid port number. Using default port 8000.", file=sys.stderr)
    uvicorn.run(app, host="0.0.0.0", port=port)