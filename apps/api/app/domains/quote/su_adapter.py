from app.domains.quote.su_schemas import SuIngestPayload


class SuAdapter:
    @staticmethod
    def validate_protocol_version(payload: SuIngestPayload) -> None:
        if payload.protocol_version != "v1":
            raise ValueError(
                f"Unsupported protocol version: {payload.protocol_version}"
            )

    @staticmethod
    def to_ingest_command(payload: SuIngestPayload) -> dict:
        """Convert a parsed SU payload to a dict command for QuoteService."""
        return {
            "idempotency_key": payload.idempotency_key,
            "protocol_version": payload.protocol_version,
            "project": {
                "code": payload.project.code,
                "name": payload.project.name,
                "client_name": payload.project.client_name,
                "address": payload.project.address,
            },
            "plugin_meta": {
                "su_version": payload.plugin_meta.su_version,
                "plugin_version": payload.plugin_meta.plugin_version,
            },
            "scenes": [
                {
                    "code": s.code,
                    "name": s.name,
                    "area_m2": str(s.area_m2),
                    "sort_order": s.sort_order,
                    "bom": [
                        {
                            "surface": b.surface,
                            "material_tag": b.material_tag,
                            "quantity": str(b.quantity),
                            "unit": b.unit,
                        }
                        for b in s.bom
                    ],
                }
                for s in payload.scenes
            ],
        }
