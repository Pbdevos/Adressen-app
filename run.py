from server.app import Config, create_server


def main():
    config = Config.from_env()
    server = create_server(config)
    print(f"Adressen-app beschikbaar op http://{config.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
