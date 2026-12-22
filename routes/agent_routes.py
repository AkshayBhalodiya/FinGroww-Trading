"""
FinGroww Trading Intelligence — Multi-Agent Swarm REST API Blueprint.
Modularized under routes/agent_routes.py.
"""

from flask import Blueprint, request, jsonify
import fingroww_market_server as srv

agent_bp = Blueprint("agent_api", __name__)


@agent_bp.before_request
def _plan_gate():
    from backend.services import entitlements_service
    return entitlements_service.gate_request("ai_swarm")


@agent_bp.get("/api/agents/status")
def get_swarm_status():
    if not srv.swarm_orchestrator:
        return jsonify({"ok": False, "error": "Swarm orchestrator not initialized"}), 503
    return jsonify({"ok": True, "data": srv.swarm_orchestrator.get_full_status()})


@agent_bp.post("/api/agents/control")
def update_swarm_control():
    if not srv.swarm_orchestrator:
        return jsonify({"ok": False, "error": "Swarm orchestrator not initialized"}), 503
    payload = request.get_json(silent=True) or {}
    mode = payload.get("mode")
    risk_profile = payload.get("risk_profile")
    is_active = payload.get("is_active")
    updated = srv.swarm_orchestrator.update_controls(mode=mode, risk_profile=risk_profile, is_active=is_active)
    return jsonify({"ok": True, "data": updated})


@agent_bp.get("/api/agents/audit")
def get_swarm_audit():
    if not srv.swarm_orchestrator:
        return jsonify({"ok": False, "error": "Swarm orchestrator not initialized"}), 503
    limit = int(request.args.get("limit", 40))
    trail = srv.swarm_orchestrator.bus.get_audit_trail(limit=limit)
    return jsonify({"ok": True, "count": len(trail), "trail": trail})


@agent_bp.post("/api/agents/approve")
def approve_swarm_signal():
    if not srv.swarm_orchestrator:
        return jsonify({"ok": False, "error": "Swarm orchestrator not initialized"}), 503
    payload = request.get_json(silent=True) or {}
    sig_id = payload.get("signal_id")
    if not sig_id:
        return jsonify({"ok": False, "error": "Missing signal_id"}), 400
    res = srv.swarm_orchestrator.approve_signal(sig_id)
    if res:
        return jsonify({"ok": True, "message": f"Signal {sig_id} approved and sent to Execution Sniper.", "signal": res})
    return jsonify({"ok": False, "error": f"Signal {sig_id} not found in pending queue"}), 404


@agent_bp.post("/api/agents/scan")
def trigger_swarm_scan():
    if not srv.swarm_orchestrator:
        return jsonify({"ok": False, "error": "Swarm orchestrator not initialized"}), 503
    res = srv.swarm_orchestrator.trigger_manual_cycle()
    return jsonify({"ok": True, "data": res})


@agent_bp.post("/api/agents/circuit-breaker/reset")
def reset_swarm_circuit_breaker():
    if not srv.swarm_orchestrator:
        return jsonify({"ok": False, "error": "Swarm orchestrator not initialized"}), 503
    srv.swarm_orchestrator.reset_circuit_breaker()
    return jsonify({"ok": True, "message": "Circuit breaker reset successfully."})


@agent_bp.get("/api/v2/agents/overview")
def v2_agents_overview_parity():
    from backend.routers.agents_v2 import agents_overview
    return jsonify(agents_overview())


@agent_bp.post("/api/v2/agents/run-cycle")
def v2_agents_run_cycle_parity():
    from backend.routers.agents_v2 import RunCycleRequest, agents_run_cycle
    payload = request.get_json(silent=True) or {}
    return jsonify(agents_run_cycle(RunCycleRequest(**payload)))


@agent_bp.get("/api/v2/agents/consensus/<symbol>")
def v2_agents_consensus_parity(symbol):
    from backend.routers.agents_v2 import agents_consensus
    user_id = request.args.get("user_id", "default")
    return jsonify(agents_consensus(symbol=symbol, user_id=user_id))


@agent_bp.get("/api/v2/agents/executions")
def v2_agents_executions_parity():
    from backend.routers.agents_v2 import agents_executions
    limit = int(request.args.get("limit", 40))
    return jsonify(agents_executions(limit=limit))


@agent_bp.get("/api/v2/agents/performance")
def v2_agents_performance_parity():
    from backend.routers.agents_v2 import agents_performance
    return jsonify(agents_performance())


@agent_bp.get("/api/v2/risk/status")
def v2_risk_status_parity():
    from backend.routers.agents_v2 import risk_status
    return jsonify(risk_status(user_id=request.args.get("user_id")))


@agent_bp.post("/api/v2/risk/kill-switch")
def v2_risk_kill_switch_parity():
    from backend.routers.agents_v2 import KillSwitchRequest, risk_kill_switch
    payload = request.get_json(silent=True) or {}
    return jsonify(risk_kill_switch(KillSwitchRequest(**payload)))


@agent_bp.get("/api/v2/risk/events")
def v2_risk_events_parity():
    from backend.routers.agents_v2 import risk_events
    limit = int(request.args.get("limit", 50))
    return jsonify(risk_events(limit=limit))
