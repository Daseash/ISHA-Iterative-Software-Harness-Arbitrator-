FROM mcr.microsoft.com/devcontainers/python:1-3.11-bookworm

# Remove expired Yarn apt source before devcontainer features run apt-get update
RUN rm -f /etc/apt/sources.list.d/yarn.list
