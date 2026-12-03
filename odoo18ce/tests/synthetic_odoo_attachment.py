"""Fixed synthetic fixture only; never accepts arbitrary database or file paths."""
import hashlib

NAME = 'synthetic attachment 824701'
CONTENT = b'private synthetic attachment\x00\x01\xff\n'
SHA1 = hashlib.sha1(CONTENT).hexdigest()
STORE_FNAME = SHA1[:2] + '/' + SHA1


def attachment_matches(record, partner_id, file_bytes):
    """Check Odoo's record, ORM bytes and filestore bytes against known fixture."""
    return (
        type(partner_id) is int and partner_id > 0
        and record.get('name') == NAME
        and record.get('res_model') == 'res.partner'
        and record.get('res_id') == partner_id
        and record.get('file_size') == len(CONTENT)
        and record.get('checksum') == SHA1
        and record.get('store_fname') == STORE_FNAME
        and record.get('raw') == CONTENT
        and file_bytes == CONTENT
    )
