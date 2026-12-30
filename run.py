from server.app import Config, create_server
from server.push import PushScheduler


def main():
    config = Config.from_env()
    server = create_server(config)
    push_scheduler = PushScheduler(server.push_service)
    push_scheduler.start()
    print(f"Adressen-app beschikbaar op http://{config.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        push_scheduler.stop()
        server.server_close()


if __name__ == "__main__":
    main()
