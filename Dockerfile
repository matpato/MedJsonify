# Airflow 2.10 on Python 3.12 (was apache/airflow:2.7.2 = Python 3.8).
# Change both values together; the constraint below keeps pip from replacing
# Airflow's own dependencies with incompatible versions.
ARG AIRFLOW_VERSION=2.10.5
ARG PYTHON_VERSION=3.12
FROM apache/airflow:${AIRFLOW_VERSION}-python${PYTHON_VERSION}
ARG AIRFLOW_VERSION
ARG PYTHON_VERSION

# Switch to root for system packages
USER root

# Install required system packages
RUN apt-get update && \
    apt-get install -y \
        gawk \
        git \
        wget \
        sed \
        grep \
        bash \
        unzip \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Create directory structure for Airflow DAGs
# These will be overridden by volume mounts, but good to have for structure
RUN mkdir -p /opt/airflow/dags/NER/ontologies/data && \
    mkdir -p /opt/airflow/dags/NER/ontologies/scripts && \
    mkdir -p /opt/airflow/dags/NER/data/blacklists && \
    mkdir -p /opt/airflow/dags/NER/data/entities && \
    mkdir -p /opt/airflow/dags/NER/data/preprocessing && \
    mkdir -p /opt/airflow/dags/jsonify/output && \
    mkdir -p /opt/airflow/dags/database && \
    mkdir -p /opt/airflow/dags/upload && \
    mkdir -p /opt/airflow/dags/utils

# Set correct permissions for Airflow directories
RUN chown -R airflow:root /opt/airflow && \
    chmod -R 775 /opt/airflow/dags

# Switch back to airflow user
USER airflow

# Python packages. "apache-airflow==<version>" is repeated so pip keeps the
# installed Airflow; jsonifyer comes from PyPI (requirements.txt), no local copy.
COPY --chown=airflow:root requirements.txt /opt/airflow/requirements.txt
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /opt/airflow/requirements.txt \
 && python -c "import sys, jsonifyer; print('Python', sys.version.split()[0], '| jsonifyer', jsonifyer.__version__, jsonifyer.__file__)"

# Happens when you run: docker compose build
COPY ./NER /opt/airflow/dags/NER
RUN find /opt/airflow/dags/NER -type f -name "*.sh" -exec chmod +x {} \; || true

# Python path: DAGs folder (+ jsonify/src as before) (jsonifyer is an installed package)
ENV PYTHONPATH="/opt/airflow/dags:/opt/airflow/dags/jsonify/src"

# Set working directory
WORKDIR /opt/airflow

# Note: Actual code files are mounted via docker-compose volumes