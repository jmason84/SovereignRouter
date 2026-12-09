# Operator console, key writer and discovery job. Runs on the router image,
# which already holds Python, FastAPI and uvicorn. No secrets are copied in.
FROM 192.168.0.28:5000/sovereign-router:v0.13.0
USER root
COPY --chmod=644 src/*.py /console/
RUN chmod 755 /console
USER sovereign
