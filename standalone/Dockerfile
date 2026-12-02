###############################################################################
#                                                                             #
# @file: standalone/Dockerfile                                                #
# @description: MedJsonify standalone image -- light, without Airflow         #
# @date: December 2026                                                        #
# @version: 3.0                                                               #
#                                                                             #
# v3: Python 3.12 (as the Airflow 2.10.5 image); jsonifyer 0.1.11 from PyPI   #
# through requirements.txt (no git clone, no patched converter); NLTK data    #
# included, so the containers need no download at run time.                   #
#                                                                             #
###############################################################################
#
# Plain Python plus the packages in requirements.txt, minus Airflow itself
# (apache-airflow and its providers are skipped). The DAG file is imported
# with a stand-in for Airflow (see run_task.py), so it is not needed.
#
# Build context = the MedJsonify main folder (run_medjsonify.sh does this).
# By hand:  docker build -f standalone/Dockerfile -t medjsonify-standalone:latest .

ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim

# Tools used by the ontology shell scripts, plus what is needed to compile a
# Python package when no ready-made one exists
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        gawk git wget curl unzip ca-certificates \
        build-essential pkg-config libxml2-dev libxslt1-dev zlib1g-dev \
 && rm -rf /var/lib/apt/lists/*

# Python packages, without Airflow (jsonifyer==0.1.11 is in requirements.txt)
COPY requirements.txt /tmp/requirements.txt
RUN grep -viE '^[[:space:]]*apache-airflow' /tmp/requirements.txt > /tmp/requirements-standalone.txt \
 && echo "Skipped for standalone mode:" \
 && (grep -iE '^[[:space:]]*apache-airflow' /tmp/requirements.txt || echo "  (nothing)") \
 && pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir --prefer-binary --default-timeout=120 --retries 10 \
        -r /tmp/requirements-standalone.txt

# Packages that Airflow would otherwise bring in (requests, tenacity, ...)
COPY standalone/requirements-extra.txt /tmp/requirements-extra.txt
RUN pip install --no-cache-dir --prefer-binary --default-timeout=120 --retries 10 \
        -r /tmp/requirements-extra.txt

# Check: the jsonifyer of requirements.txt (PyPI) is the one installed
RUN python -c "import sys, jsonifyer; from jsonifyer.converter.python_converter import _pair_value; \
print('Python', sys.version.split()[0], '| jsonifyer', jsonifyer.__version__, jsonifyer.__file__)"

# NLTK data for NER/Biomedical_preprocessing.py, in a folder NLTK always searches
RUN python -m nltk.downloader -d /usr/local/share/nltk_data punkt_tab stopwords

# Same folder layout and import path as the Airflow containers
# (no jsonifyer_src: run_medjsonify.sh adds it only with JSONIFYER_DEV=1)
RUN mkdir -p /opt/airflow/dags /opt/airflow/logs && chmod -R 777 /opt/airflow
ENV PYTHONPATH=/opt/airflow/dags:/opt/airflow/dags/jsonify/src \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp
WORKDIR /opt/airflow