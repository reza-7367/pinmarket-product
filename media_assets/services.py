import hashlib
import io
import logging
import uuid
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError
from django.core.files.base import ContentFile
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .models import MediaAsset, MediaDerivative, MediaAssetAuditEvent
from .storage import get_private_media_storage


logger = logging.getLogger(__name__)


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_DERIVATIVE_EDGE = 2400
PROCESSOR_VERSION = "1"
PROFILE = "catalog-webp-2400-v1"
_ALLOWED_FORMATS = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}


def _active_actor(actor):
    if (
        actor is None
        or not getattr(actor, "is_authenticated", False)
        or not getattr(actor, "is_active", False)
        or not getattr(actor, "pk", None)
    ):
        raise ValidationError("An active authenticated actor is required.")


def _image_payload(uploaded_file):
    try:
        raw = uploaded_file.read(MAX_UPLOAD_BYTES + 1)
    except Exception as exc:
        raise ValidationError("The uploaded file could not be read.") from exc
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError("Image must be non-empty and no larger than 10 MiB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe = Image.open(io.BytesIO(raw))
            image_format = probe.format
            if image_format not in _ALLOWED_FORMATS:
                raise ValidationError("Only JPEG, PNG and WebP raster images are accepted.")
            # Dimensions are available from the image header; reject oversized
            # inputs before verify(), EXIF transforms, or pixel decoding.
            header_width, header_height = probe.size
            if header_width * header_height > MAX_IMAGE_PIXELS:
                raise ValidationError("Image dimensions exceed the permitted pixel limit.")
            probe.verify()
            image = Image.open(io.BytesIO(raw))
            if getattr(image, "is_animated", False) or getattr(image, "n_frames", 1) > 1:
                raise ValidationError("Animated images are not accepted by the Catalog image pipeline.")
            image = ImageOps.exif_transpose(image)
            original_width, original_height = image.size
            image.thumbnail((MAX_DERIVATIVE_EDGE, MAX_DERIVATIVE_EDGE), Image.Resampling.LANCZOS)
            if image.mode not in ("RGB", "RGBA"):
                has_alpha = "A" in image.getbands() or "transparency" in image.info
                image = image.convert("RGBA" if has_alpha else "RGB")
            output = io.BytesIO()
            image.save(output, format="WEBP", quality=86, method=6)
            derivative_width, derivative_height = image.size
    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValidationError("The uploaded file is not a safe, decodable raster image.") from exc
    return raw, output.getvalue(), image_format, original_width, original_height, derivative_width, derivative_height


def _ingest_image_asset(
    *,
    uploaded_file,
    actor,
    source_kind=MediaAsset.SourceKind.USER_UPLOAD,
    permitted_usage_scope=MediaAsset.UsageScope.CATALOG,
    rights_basis="",
    rights_evidence_reference="",
    attribution="",
    _preflight=None,
):
    """Store a private original and normalized WebP derivative in quarantine.

    Rights approval is a separate action; ingestion never makes an asset READY.
    """
    _active_actor(actor)
    if source_kind not in MediaAsset.SourceKind.values:
        raise ValidationError("Invalid media source kind.")
    if permitted_usage_scope not in MediaAsset.UsageScope.values:
        raise ValidationError("Invalid permitted media usage scope.")
    raw, derivative_bytes, image_format, original_width, original_height, derivative_width, derivative_height = _image_payload(uploaded_file)
    mime_type, extension = _ALLOWED_FORMATS[image_format]
    asset_id = uuid.uuid4()
    storage = get_private_media_storage()
    original_key = f"quarantine/{asset_id.hex}/original.{extension}"
    derivative_key = f"quarantine/{asset_id.hex}/{PROFILE}.webp"
    saved_original = saved_derivative = None
    try:
        # The try surrounds the complete durable transaction, including its
        # commit. A commit-time failure must also trigger file compensation.
        with transaction.atomic(durable=True):
            if _preflight is not None:
                _preflight()
            saved_original = storage.save(original_key, ContentFile(raw))
            saved_derivative = storage.save(derivative_key, ContentFile(derivative_bytes))
            now = timezone.now()
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('pinmarket.media_processing_asset_id', %s, true)",
                    [str(asset_id)],
                )
            asset = MediaAsset.objects.create(
                id=asset_id,
                storage_backend="PRIVATE_FILESYSTEM",
                storage_key=saved_original,
                original_filename=(getattr(uploaded_file, "name", "") or "")[:255],
                declared_content_type=(getattr(uploaded_file, "content_type", "") or "")[:120],
                detected_content_type=mime_type,
                byte_size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                width=original_width,
                height=original_height,
                status=MediaAsset.Status.QUARANTINED,
                source_kind=source_kind,
                permitted_usage_scope=permitted_usage_scope,
                rights_basis=rights_basis,
                rights_evidence_reference=rights_evidence_reference,
                attribution=attribution,
                uploaded_by=actor,
                processed_at=now,
            )
            MediaDerivative.objects.create(
                asset=asset,
                profile=PROFILE,
                processor_version=PROCESSOR_VERSION,
                storage_key=saved_derivative,
                content_type="image/webp",
                byte_size=len(derivative_bytes),
                sha256=hashlib.sha256(derivative_bytes).hexdigest(),
                width=derivative_width,
                height=derivative_height,
            )
            MediaAssetAuditEvent.objects.create(
                asset=asset,
                actor=actor,
                action=MediaAssetAuditEvent.Action.INGESTED,
                before_status="",
                after_status=MediaAsset.Status.QUARANTINED,
                details={"profile": PROFILE, "processor_version": PROCESSOR_VERSION},
            )
        return asset
    except Exception:
        for saved_key in (saved_derivative, saved_original):
            if saved_key:
                try:
                    storage.delete(saved_key)
                except Exception:
                    logger.exception("Failed to clean up private media file %s", saved_key)
        raise


def _verify_stored_asset_and_derivatives(asset):
    storage = get_private_media_storage()
    if not storage.exists(asset.storage_key):
        raise ValidationError("The quarantined original is missing from private storage.")
    digest = hashlib.sha256()
    byte_count = 0
    with storage.open(asset.storage_key, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
            byte_count += len(chunk)
    if digest.hexdigest() != asset.sha256 or byte_count != asset.byte_size:
        raise ValidationError("The quarantined original checksum or size does not match its metadata.")

    derivatives = list(asset.derivatives.all())
    if not derivatives:
        raise ValidationError("A processed derivative is required before rights review.")
    for derivative in derivatives:
        if not storage.exists(derivative.storage_key):
            raise ValidationError("A processed derivative is missing from private storage.")
        digest = hashlib.sha256()
        byte_count = 0
        with storage.open(derivative.storage_key, "rb") as output_file:
            for chunk in iter(lambda: output_file.read(1024 * 1024), b""):
                digest.update(chunk)
                byte_count += len(chunk)
        if digest.hexdigest() != derivative.sha256 or byte_count != derivative.byte_size:
            raise ValidationError("A derivative checksum or size does not match its metadata.")
        try:
            with storage.open(derivative.storage_key, "rb") as output_file:
                image = Image.open(output_file)
                if image.format != "WEBP" or image.size != (derivative.width, derivative.height):
                    raise ValidationError("Derivative format or dimensions do not match its metadata.")
                image.verify()
        except (UnidentifiedImageError, OSError) as exc:
            raise ValidationError("A processed derivative is not a valid WebP image.") from exc


@transaction.atomic
def _review_media_asset_rights(
    *,
    asset_id,
    reviewer,
    approved,
    rights_basis,
    permitted_usage_scope,
    rights_evidence_reference="",
    attribution="",
    rejection_reason="",
):
    _active_actor(reviewer)
    asset = MediaAsset.objects.select_for_update().get(pk=asset_id)
    if asset.status != MediaAsset.Status.QUARANTINED or asset.rights_status != MediaAsset.RightsStatus.PENDING:
        raise ValidationError("Only quarantined assets awaiting rights review can be reviewed.")
    if asset.uploaded_by_id == reviewer.pk:
        raise ValidationError("The uploader cannot approve their own media rights.")
    _verify_stored_asset_and_derivatives(asset)
    if permitted_usage_scope not in MediaAsset.UsageScope.values:
        raise ValidationError("Invalid permitted media usage scope.")
    if approved and not (rights_basis or "").strip():
        raise ValidationError("An approved asset must record its rights basis.")
    if approved and not (rights_evidence_reference or "").strip():
        raise ValidationError("An approved asset must reference rights evidence.")
    status = MediaAsset.Status.READY if approved else MediaAsset.Status.REJECTED
    rights_status = MediaAsset.RightsStatus.APPROVED if approved else MediaAsset.RightsStatus.REJECTED
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('pinmarket.media_asset_review_id', %s, true)",
            [str(asset.pk)],
        )
    MediaAsset.objects.filter(pk=asset.pk).update(
        status=status,
        rights_status=rights_status,
        permitted_usage_scope=permitted_usage_scope,
        rights_basis=(rights_basis or "").strip(),
        rights_evidence_reference=rights_evidence_reference or "",
        attribution=attribution or "",
        reviewed_by=reviewer,
        reviewed_at=timezone.now(),
        rejection_reason="" if approved else (rejection_reason or "Rights review rejected."),
    )
    asset.refresh_from_db()
    MediaAssetAuditEvent.objects.create(
        asset=asset,
        actor=reviewer,
        action=(
            MediaAssetAuditEvent.Action.RIGHTS_APPROVED
            if approved else MediaAssetAuditEvent.Action.RIGHTS_REJECTED
        ),
        before_status=MediaAsset.Status.QUARANTINED,
        after_status=status,
        details={
            "rights_basis": (rights_basis or "").strip(),
            "permitted_usage_scope": permitted_usage_scope,
            "evidence_reference_present": bool(rights_evidence_reference),
            "rejection_reason": "" if approved else (rejection_reason or "Rights review rejected."),
        },
    )
    return asset
