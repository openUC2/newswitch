# docker/wheels: try a uc2_cam_py that is not released

The image installs uc2_cam_py's released wheel (`backend/pyproject.toml`, extra `camera`). A wheel
in this folder replaces it, if it fits the image: Python 3.12 (`cp312`) and the machine it is built
on. Wheels here are git-ignored, so the images of GitHub Actions never use one.

```bash
cd UC2_cam_py && tools/wheels.sh build 3.12          # needs Docker; a few minutes on a Raspberry Pi 5
cp dist/uc2_cam_py-*-cp312-*.whl ../newswitch/docker/wheels/
cd ../newswitch && just prod-build                   # newswitch:local
```

Delete the wheel to go back to the release. How the drivers get into the wheel:
[docs/CAMERA-DRIVERS.md](../../docs/CAMERA-DRIVERS.md).
