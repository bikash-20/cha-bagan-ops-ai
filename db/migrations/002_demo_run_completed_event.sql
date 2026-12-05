ALTER TABLE incident_events
    DROP CONSTRAINT IF EXISTS incident_events_event_type_check;

ALTER TABLE incident_events
    ADD CONSTRAINT incident_events_event_type_check CHECK (
        event_type IN (
            'incident_detected', 'indicator_computed', 'cause_attributed',
            'cause_declined', 'severity_changed', 'plan_proposed',
            'approval_requested', 'action_executed', 'action_replayed',
            'action_refused', 'recovery_verified', 'incident_resolved',
            'incident_escalated', 'incident_reopened',
            'prompt_injection_detected', 'guardrail_rejected',
            'correction_recorded', 'demo_run_completed'
        )
    );
