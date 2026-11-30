from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.api.v1.routes import router as api_router

load_dotenv()

app = FastAPI(
    title="Landa Smart Exam API",
    version="2.0.0",
    description="سرویس پردازش بدون توهم و قفل استناد لاندا"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "ok", "system": "Landa Core Active"}


# سرو کردن مستقیم فایل‌های فرانت‌اند در ریشه دامنه (آخرین خط فایل بماند)
frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")