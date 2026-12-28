"""Run by the Windows task ControlHubDesktop. See agent/desktop.py."""
import sys

from agent.desktop import main

main(sys.argv[1] if len(sys.argv) > 1 else '')
