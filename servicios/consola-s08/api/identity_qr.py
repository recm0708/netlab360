"""Representación PNG local del URI TOTP, sin servicios remotos ni almacenamiento."""
import base64
from io import BytesIO

import qrcode
from qrcode.image.pil import PilImage


def png_base64(uri):
    """Crear un QR acotado con zona silenciosa; la respuesta contiene una semilla sensible."""
    if not isinstance(uri, str) or not uri.startswith('otpauth://totp/NETLAB360:') or len(uri) > 512:
        raise ValueError('INVALID_PROVISIONING_URI')
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=6, border=4)
    qr.add_data(uri)
    qr.make(fit=True)
    buffer = BytesIO()
    qr.make_image(image_factory=PilImage, fill_color='black', back_color='white').save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode('ascii')
