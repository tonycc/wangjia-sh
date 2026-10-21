# Shared bake targets so verify-model can build blender-runtime and acceptance
# inside the same buildx builder (docker-container cannot see `docker load` images).
target "blender-runtime" {
  context    = "."
  dockerfile = "infra/model-derivation/Dockerfile.blender-runtime"
  platforms  = ["linux/amd64"]
}

target "acceptance" {
  context    = "."
  dockerfile = "infra/model-derivation/Dockerfile"
  target     = "acceptance"
  platforms  = ["linux/amd64"]
  contexts = {
    "wangjia-sh-blender-runtime:4.5.12" = "target:blender-runtime"
  }
  args = {
    BLENDER_RUNTIME_IMAGE = "wangjia-sh-blender-runtime:4.5.12"
  }
}
