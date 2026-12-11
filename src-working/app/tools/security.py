from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pikepdf
import pymupdf as fitz

from app.tools.common import open_pdf_with_password


def protect_pdf(
    input_pdf: Path,
    output_pdf: Path,
    user_password: str,
    owner_password: str | None = None,
    allow_print: bool = True,
    allow_copy: bool = False,
) -> dict[str, Any]:
    if not user_password:
        raise ValueError("Provide a user_password to protect the PDF.")
    owner_pw = owner_password or user_password

    perms = fitz.PDF_PERM_ACCESSIBILITY
    if allow_print:
        perms |= fitz.PDF_PERM_PRINT
    if allow_copy:
        perms |= fitz.PDF_PERM_COPY

    doc = fitz.open(input_pdf)
    try:
        doc.save(
            output_pdf,
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=user_password,
            owner_pw=owner_pw,
            permissions=perms,
        )
        return {
            "encryption": "AES-256",
            "allow_print": allow_print,
            "allow_copy": allow_copy,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def unlock_pdf(
    input_pdf: Path,
    output_pdf: Path,
    password: str,
) -> dict[str, Any]:
    if not password:
        raise ValueError("Provide the password to unlock the PDF.")
    try:
        with pikepdf.open(input_pdf, password=password) as pdf:
            pdf.save(output_pdf)
    except pikepdf.PasswordError as exc:
        raise ValueError("Incorrect password for this PDF.") from exc

    return {"unlocked": True, "size_after": output_pdf.stat().st_size}


def _generate_self_signed_cert(signer_name: str):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, signer_name or "Folio PDF Signer"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Folio Local Signer"),
        ]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return key, cert


def digital_sign_pdf(
    input_pdf: Path,
    output_pdf: Path,
    signer_name: str = "Folio User",
    reason: str = "Document approval",
    location: str = "Local",
    password: str | None = None,
) -> dict[str, Any]:
    import tempfile
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers

    src_bytes = input_pdf.read_bytes()
    if password:
        d = open_pdf_with_password(input_pdf, password)
        src_bytes = d.tobytes()
        d.close()

    key, cert = _generate_self_signed_cert(signer_name)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        key_p = tmp_dir / "signer_key.pem"
        cert_p = tmp_dir / "signer_cert.pem"
        key_p.write_bytes(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        signer = signers.SimpleSigner.load(
            str(key_p), str(cert_p), ca_chain_files=None, key_passphrase=None
        )

        src_p = tmp_dir / "src.pdf"
        src_p.write_bytes(src_bytes)
        with src_p.open("rb") as inf:
            w = IncrementalPdfFileWriter(inf)
            fields.append_signature_field(
                w,
                sig_field_spec=fields.SigFieldSpec(
                    sig_field_name=f"FolioSig_{datetime.datetime.now().strftime('%H%M%S')}",
                    box=(36, 24, 240, 68),
                ),
            )
            meta = signers.PdfSignatureMetadata(
                field_name=None,
                reason=reason,
                location=location,
                name=signer_name,
            )
            # Get the appended field name
            sig_field_name = list(w.root["/AcroForm"]["/Fields"])[-1].get_object()["/T"]
            meta = signers.PdfSignatureMetadata(
                field_name=str(sig_field_name),
                reason=reason,
                location=location,
                name=signer_name,
            )
            with output_pdf.open("wb") as outf:
                signers.sign_pdf(w, meta, signer=signer, output=outf)

    return {
        "signer": signer_name,
        "reason": reason,
        "algorithm": "RSA-2048 / SHA-256 PKCS#7 (pyHanko)",
        "size_after": output_pdf.stat().st_size,
    }


def metadata_editor(
    input_pdf: Path,
    output_pdf: Path,
    title: str | None = None,
    author: str | None = None,
    subject: str | None = None,
    keywords: str | None = None,
    creator: str | None = None,
    strip_all: bool = False,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        if strip_all:
            doc.set_metadata({})
        else:
            meta = dict(doc.metadata or {})
            if title is not None:
                meta["title"] = title
            if author is not None:
                meta["author"] = author
            if subject is not None:
                meta["subject"] = subject
            if keywords is not None:
                meta["keywords"] = keywords
            if creator is not None:
                meta["creator"] = creator
            doc.set_metadata(meta)
        doc.save(output_pdf, garbage=4, deflate=True)
        return {
            "stripped": strip_all,
            "metadata": doc.metadata,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def security_check(
    input_pdf: Path,
    report_path: Path,
    password: str | None = None,
) -> dict[str, Any]:
    raw_doc = fitz.open(input_pdf)
    encrypted = bool(raw_doc.is_encrypted)
    needs_pass = bool(raw_doc.needs_pass)
    if needs_pass and password:
        raw_doc.authenticate(password)

    try:
        perms = raw_doc.permissions
        js_count = 0
        annot_count = 0
        widget_count = 0
        sig_count = 0
        if not raw_doc.needs_pass:
            for page in raw_doc:
                annot_count += len(list(page.annots() or []))
                for w in page.widgets() or []:
                    widget_count += 1
                    if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                        sig_count += 1
            for xref in range(1, raw_doc.xref_length()):
                obj = raw_doc.xref_object(xref)
                if "/JavaScript" in obj or "/JS" in obj:
                    js_count += 1

        meta = dict(raw_doc.metadata or {}) if not raw_doc.needs_pass else {}
        report = {
            "filename": input_pdf.name,
            "size_bytes": input_pdf.stat().st_size,
            "encrypted": encrypted,
            "requires_password_to_open": needs_pass,
            "permissions": {
                "print": bool(perms & fitz.PDF_PERM_PRINT),
                "copy": bool(perms & fitz.PDF_PERM_COPY),
                "modify": bool(perms & fitz.PDF_PERM_MODIFY),
                "annotate": bool(perms & fitz.PDF_PERM_ANNOTATE),
            },
            "digital_signatures": sig_count,
            "annotations": annot_count,
            "form_fields": widget_count,
            "embedded_javascript_objects": js_count,
            "metadata_present": {k: v for k, v in meta.items() if v},
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
    finally:
        raw_doc.close()
