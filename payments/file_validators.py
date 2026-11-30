"""
File upload validation utilities.
Uses Pillow to verify actual image content — not just the MIME type supplied by the client.
"""
import io
import os
from django.conf import settings
from rest_framework.response import Response
from rest_framework import status as http_status

# Defaults — overridden by settings if present
MAX_SIZE = getattr(settings, 'FILE_UPLOAD_MAX_SIZE', 5 * 1024 * 1024)
ALLOWED_IMAGE_TYPES = getattr(
    settings, 'ALLOWED_IMAGE_CONTENT_TYPES',
    {'image/jpeg', 'image/png', 'image/webp'}
)
ALLOWED_DOCUMENT_TYPES = getattr(
    settings, 'ALLOWED_DOCUMENT_CONTENT_TYPES',
    {'image/jpeg', 'image/png', 'image/webp', 'application/pdf'}
)
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
ALLOWED_DOCUMENT_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.pdf'}

# Pillow format → MIME type mapping
PILLOW_FORMAT_TO_MIME = {
    'JPEG': 'image/jpeg',
    'PNG': 'image/png',
    'WEBP': 'image/webp',
}


def _check_size(uploaded_file):
    if uploaded_file.size > MAX_SIZE:
        mb = MAX_SIZE // (1024 * 1024)
        return f'File too large. Maximum allowed size is {mb} MB.'
    return None


def _check_extension(uploaded_file, allowed_extensions):
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if ext not in allowed_extensions:
        # Do not echo the raw user-supplied filename in the error message
        return f'File type not allowed. Allowed extensions: {sorted(allowed_extensions)}'
    return None


def _verify_image_content(uploaded_file):
    """
    Use Pillow to verify the file is actually a valid image.
    Returns (mime_type, error_message).
    """
    try:
        from PIL import Image
        uploaded_file.seek(0)
        img = Image.open(io.BytesIO(uploaded_file.read()))
        img.verify()  # raises on corrupt/invalid image
        uploaded_file.seek(0)
        fmt = img.format
        mime = PILLOW_FORMAT_TO_MIME.get(fmt)
        if not mime:
            return None, f'Unsupported image format: {fmt}'
        return mime, None
    except Exception:
        uploaded_file.seek(0)
        return None, 'File content is not a valid image.'


def validate_image_upload(uploaded_file):
    """
    Validate an image upload. Returns an error Response or None if valid.
    Checks: size, extension, actual image content via Pillow.
    """
    if not uploaded_file:
        return Response({'error': 'No file provided.'}, status=http_status.HTTP_400_BAD_REQUEST)

    err = _check_size(uploaded_file)
    if err:
        return Response({'error': err}, status=http_status.HTTP_400_BAD_REQUEST)

    err = _check_extension(uploaded_file, ALLOWED_IMAGE_EXTENSIONS)
    if err:
        return Response({'error': err}, status=http_status.HTTP_400_BAD_REQUEST)

    mime, err = _verify_image_content(uploaded_file)
    if err:
        return Response({'error': err}, status=http_status.HTTP_400_BAD_REQUEST)

    if mime not in ALLOWED_IMAGE_TYPES:
        return Response(
            {'error': f'Image type "{mime}" is not allowed.'},
            status=http_status.HTTP_400_BAD_REQUEST
        )
    return None


def validate_document_upload(uploaded_file):
    """
    Validate a document upload (image or PDF).
    Returns an error Response or None if valid.
    """
    if not uploaded_file:
        return Response({'error': 'No file provided.'}, status=http_status.HTTP_400_BAD_REQUEST)

    err = _check_size(uploaded_file)
    if err:
        return Response({'error': err}, status=http_status.HTTP_400_BAD_REQUEST)

    ext = os.path.splitext(uploaded_file.name)[1].lower()
    err = _check_extension(uploaded_file, ALLOWED_DOCUMENT_EXTENSIONS)
    if err:
        return Response({'error': err}, status=http_status.HTTP_400_BAD_REQUEST)

    if ext == '.pdf':
        # Verify PDF magic bytes: %PDF
        uploaded_file.seek(0)
        header = uploaded_file.read(4)
        uploaded_file.seek(0)
        if header != b'%PDF':
            return Response(
                {'error': 'File claims to be a PDF but content is invalid.'},
                status=http_status.HTTP_400_BAD_REQUEST
            )
        return None

    # For image documents, use Pillow
    mime, err = _verify_image_content(uploaded_file)
    if err:
        return Response({'error': err}, status=http_status.HTTP_400_BAD_REQUEST)

    if mime not in ALLOWED_DOCUMENT_TYPES:
        return Response(
            {'error': f'Document type "{mime}" is not allowed.'},
            status=http_status.HTTP_400_BAD_REQUEST
        )
    return None
