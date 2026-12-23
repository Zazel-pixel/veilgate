"""Entry point of the frozen executable: `veilgate` with any subcommand."""

import multiprocessing

from veilgate.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
