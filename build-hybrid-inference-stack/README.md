<div align="center">
  <img src="https://github.com/regolo-ai/tutorials/raw/main/static-assets/regolo-logo-light-background.svg" alt="Regolo.ai Logo" width="300" />
</div>

# Small Language Models Are Growing Up: How to Build a Hybrid Inference Stack Without Sacrificing Quality

<div align="center">
  <img src="https://img.shields.io/badge/build-passing-brightgreen.svg" alt="Build passing" />
  <img src="https://img.shields.io/badge/python-3.10+-blue.svg?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Code-Runnable_Examples-2ea44f.svg" alt="Code: Runnable Examples" />
  <img src="https://img.shields.io/badge/GPU-100%25_Ready-0078D4.svg" alt="GPU 100% Ready" />
  <img src="https://img.shields.io/badge/API-OpenAI_Compatible-313236.svg" alt="API OpenAI Compatible" />
  <img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT" />
</div>

<br />

Production-ready tutorial code for the article:
https://regolo.ai/small-language-models-are-growing-up-how-to-build-a-hybrid-inference-stack-without-sacrificing-quality/

This example shows how to route every incident through Regolo while keeping the code path simple, observable, and easy to run locally.

## What This Demo Does

This script takes a production incident description and turns it into a structured Regolo response.

It can:
- load local `.env` values automatically
- send every request directly to Regolo's chat completions endpoint
- parse the model output into JSON when possible
- fall back to a safe structured response if the model returns invalid JSON
- print readable, colorized status logs in the terminal

## How It Works

1. The script loads environment variables from `.env` in the same folder.
2. `route_incident` sends the ticket into the Regolo-only flow.
3. `ask_regolo` builds the prompt and sends it to the Regolo API.
4. The response is parsed as JSON and printed to stdout.
5. If the output is not valid JSON, the script returns a safe fallback payload.

## Project Structure

- `main.py`: Regolo request flow, response parsing, and terminal logging
- `.env`: local environment variables, including `REGOLO_API_KEY`

## Quick Start

```bash
cd build-hybrid-inference-stack
python3 -m venv .venv
source .venv/bin/activate
pip install colorama certifi
python3 main.py
```

Configure `.env`:

```bash
REGOLO_API_KEY=your_key_here
REGOLO_BASE_URL=https://api.regolo.ai/v1
REGOLO_MODEL=Llama-3.3-70B-Instruct
# REGOLO_REASONING_MODEL is also supported as a fallback
```

## Runtime Notes

- `colorama` is used to color the log stages.
- `certifi` is optional but recommended for TLS verification on local Python installs.
- The script is Regolo-only: there is no local router or offline fallback path.

## Article

- [Read the article](https://regolo.ai/small-language-models-are-growing-up-how-to-build-a-hybrid-inference-stack-without-sacrificing-quality/)

## Labels

- `Python`
- `Runnable`
- `OpenAI Compatible`
- `Logging`

### How to Use
1. Clone this repository: `git clone https://github.com/regolo-ai/tutorials.git`
2. Navigate to the desired tutorial folder.
3. Follow the instructions in the folder's README.md. 
4. Get a free API key from Regolo to run the code: [Sign Up for Free Trial](https://regolo.ai/pricing).
5. Run the code and see the results in minutes.
