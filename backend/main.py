"""Backend CLI and ASGI entrypoint with shared YAML/mode selection."""

import os
import sys

if __name__ == "__main__":
    if "_NEWSWITCH_PROFILE_BOOT" in os.environ or any(a in ("-h", "--help") for a in sys.argv):
        from newswitch.app import main

        main()
    else:
        from profile_runner import run

        sys.exit(run(sys.argv[1:]))
else:
    # ASGI embedding keeps ownership of its own process lifecycle.
    from newswitch.app import create_app, load_app_config
    from newswitch.logging_setup import configure_logging

    load_config = load_app_config
    config = load_config()
    configure_logging(config.log_to_terminal, config.log_to_file, config.log_file_path)
    app = create_app(config)
