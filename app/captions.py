"""Optional local image captions. Captions are annotations, not source quotations."""
from app.config import load_config


class ImageCaptioner:
    def __init__(self):
        self.config = load_config("vision.yaml")
        self.processor = None
        self.model = None

    def caption(self, image) -> str:
        if self.model is None:
            from transformers import BlipForConditionalGeneration, BlipProcessor
            options = {"revision": self.config["caption_revision"], "local_files_only": True}
            self.processor = BlipProcessor.from_pretrained(self.config["caption_model"], **options)
            self.model = BlipForConditionalGeneration.from_pretrained(self.config["caption_model"], **options)
            self.model.eval()
        import torch
        inputs = self.processor(images=image.convert("RGB"), return_tensors="pt")
        with torch.inference_mode():
            tokens = self.model.generate(**inputs, max_new_tokens=self.config["max_new_tokens"])
        return self.processor.decode(tokens[0], skip_special_tokens=True).strip()
