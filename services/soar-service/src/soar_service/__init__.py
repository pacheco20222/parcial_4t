def main() -> None:
    import uvicorn

    uvicorn.run(
        "soar_service.api:create_app",
        factory=True,
        host="0.0.0.0",
        port=8000,
        proxy_headers=False,
        access_log=False,
        log_config=None,
    )
