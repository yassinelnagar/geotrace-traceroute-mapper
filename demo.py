"""Demo: trace routes to sites on several continents and put them on one map.

    sudo python demo.py            # Linux/macOS (raw sockets for Scapy)
    python demo.py                 # Windows, from an Administrator terminal

Without root it falls back to the system traceroute automatically.
"""
from geotrace.cli import main

TARGETS = [
    "www.bbc.co.uk",        # Europe - UK
    "www.uni-ulm.de",       # Europe - Germany
    "www.u-tokyo.ac.jp",    # Asia - Japan
    "www.baidu.com",        # Asia - China
    "www.usp.br",           # South America
    "www.sydney.edu.au",    # Oceania
]

if __name__ == "__main__":
    main(TARGETS + ["-o", "demo_world_routes.html", "--json", "demo_routes.json", "--open"])
    # Variations worth screenshotting for the report:
    #   python -m geotrace www.u-tokyo.ac.jp --color-by network --open
    #   python -m geotrace www.bbc.co.uk --runs 3 --open
