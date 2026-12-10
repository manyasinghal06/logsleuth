from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="inventory-service")


class StockItem(BaseModel):
    item_id: int
    name: str
    quantity: int


# Temporary fake data. Replaced by Postgres in a later step.
FAKE_DB = {
    1: StockItem(item_id=1, name="keyboard", quantity=25),
    2: StockItem(item_id=2, name="mouse", quantity=40),
    3: StockItem(item_id=3, name="monitor", quantity=0),
}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "inventory-service"}


@app.get("/stock/{item_id}", response_model=StockItem)
async def get_stock(item_id: int):
    item = FAKE_DB.get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    return item