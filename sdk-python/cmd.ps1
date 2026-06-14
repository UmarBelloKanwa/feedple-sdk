# for setting the python version to use
pyenv shell feedple-sdk

# for activating virtual env
pyenv activate feedple-sdk

# installing dependencies
pip install -e ".[dev]"

# for running tests, use the following command:
hatch run test

# Show me your current folder structure:
find src -type f -name "*.py" | sort