"""Sistema multiagente para captação e triagem de editais de PD&I."""
import os

# Tudo roda localmente: desliga a telemetria e o rastreamento do CrewAI antes de
# qualquer import dele. Com setdefault, quem quiser ainda pode ligar pelo ambiente.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
