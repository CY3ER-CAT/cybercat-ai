import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()  # helper processes re-run this file in the packaged app
    from app.main import main

    main()
