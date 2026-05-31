# VexGateway — Agent Context
VexGateway is the internal AI provider gateway for Vexon OS.
It is NOT a public marketplace in v1.
It normalizes multiple provider types behind one internal interface.
Core modules:
- provider_registry.py
- adapter_base.py
- router.py
- fallback_manager.py
- usage_meter.py
- health_monitor.py
Internal API port: 8768
Called by: Vexon OS Provider Connector
Future integrations: VexIQ, VexCTX, VexIndex
