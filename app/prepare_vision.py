"""Download the configured caption model for subsequent local use."""
from app.config import load_config


def main():
    from huggingface_hub import snapshot_download
    config = load_config("vision.yaml")
    path = snapshot_download(
        config["caption_model"], revision=config["caption_revision"],
        allow_patterns=["*.json", "vocab.txt", "pytorch_model.bin", "model.safetensors"],
    )
    print(path)


if __name__ == "__main__":
    main()
