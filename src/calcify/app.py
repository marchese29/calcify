from fastapi import FastAPI

from calcify.api import router as api_router

app = FastAPI(title='calcify')
app.include_router(api_router)


@app.get('/')
def root() -> dict[str, str]:
    return {'message': 'Hello, world'}
