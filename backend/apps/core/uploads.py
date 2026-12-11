from pathlib import PurePath

from PIL import Image, UnidentifiedImageError
from rest_framework.exceptions import ValidationError


MAX_DOCUMENT_SIZE = 10 * 1024 * 1024
MAX_PHOTO_SIZE = 5 * 1024 * 1024
ALLOWED_FILE_SIGNATURES = {
    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    ".webp": ("image/webp", lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"),
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def validate_private_upload(upload, *, image_only=False):
    if upload is None:
        raise ValidationError({"file": "Select a file to upload."})
    if upload.size <= 0:
        raise ValidationError({"file": "The uploaded file is empty."})
    max_size = MAX_PHOTO_SIZE if image_only else MAX_DOCUMENT_SIZE
    if upload.size > max_size:
        raise ValidationError({"file": f"File size must not exceed {max_size // (1024 * 1024)} MB."})

    extension = PurePath(upload.name.replace("\\", "/")).suffix.lower()
    signature = ALLOWED_FILE_SIGNATURES.get(extension)
    if not signature or (image_only and extension not in IMAGE_EXTENSIONS):
        raise ValidationError({"file": "Upload a PDF or a supported JPEG, PNG, or WebP image."})

    header = upload.read(16)
    upload.seek(0)
    mime_type, matches = signature
    if not matches(header):
        raise ValidationError({"file": "The file content does not match its supported file type."})
    if extension in IMAGE_EXTENSIONS:
        upload.seek(0)
        try:
            with Image.open(upload) as image:
                if image.width * image.height > 25_000_000:
                    raise ValidationError({"file": "Image dimensions must not exceed 25 megapixels."})
                expected_format = {
                    ".jpg": "JPEG",
                    ".jpeg": "JPEG",
                    ".png": "PNG",
                    ".webp": "WEBP",
                }[extension]
                if image.format != expected_format:
                    raise ValidationError({"file": "The image format does not match the file extension."})
                image.verify()
        except ValidationError:
            raise
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise ValidationError({"file": "The uploaded image is invalid or unsafe."}) from exc
        finally:
            upload.seek(0)
    return mime_type
