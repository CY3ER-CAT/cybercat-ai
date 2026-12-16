#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    fs,
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Mutex,
    },
    thread,
    time::{Duration, Instant},
};

use tauri::Emitter;
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    AppHandle, LogicalSize, Manager, RunEvent, WebviewWindow, WindowEvent,
};

const PORT: u16 = 8737;

#[derive(Default)]
struct Backend {
    child: Mutex<Option<Child>>,
    quitting: AtomicBool,
}

#[derive(serde::Serialize)]
struct Connection {
    url: String,
    token: String,
}

/// Matches platformdirs.user_data_dir on the Python side.
fn data_dir(app: &AppHandle) -> Result<PathBuf, String> {
    if let Ok(path) = std::env::var("CY3ER_HOME") {
        return Ok(path.into());
    }
    app.path()
        .local_data_dir()
        .map(|p| p.join("CY3ER-CAT"))
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn connection(app: AppHandle) -> Result<Connection, String> {
    let token = fs::read_to_string(data_dir(&app)?.join("local.token"))
        .map_err(|_| "The service is still starting".to_string())?;
    Ok(Connection {
        url: format!("http://127.0.0.1:{PORT}"),
        token: token.trim().into(),
    })
}

#[tauri::command]
fn open_url(url: String) -> Result<(), String> {
    if !(url.starts_with("https://") || url.starts_with("http://")) {
        return Err("Only web links can be opened".into());
    }
    open::that_detached(url).map_err(|e| e.to_string())
}

#[tauri::command]
fn set_compact(window: WebviewWindow, compact: bool) -> Result<(), String> {
    let (w, h) = if compact { (400.0, 620.0) } else { (1320.0, 860.0) };
    window.set_fullscreen(false).map_err(|e| e.to_string())?;
    window.set_always_on_top(compact).map_err(|e| e.to_string())?;
    window.set_size(LogicalSize::new(w, h)).map_err(|e| e.to_string())
}

#[tauri::command]
fn toggle_fullscreen(window: WebviewWindow) -> Result<(), String> {
    let on = window.is_fullscreen().map_err(|e| e.to_string())?;
    window.set_fullscreen(!on).map_err(|e| e.to_string())
}

/// The .app bundle on macOS, the .exe on Windows.
#[tauri::command]
fn app_path() -> Result<String, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let bundle = exe
        .ancestors()
        .find(|p| p.extension().is_some_and(|e| e == "app"))
        .unwrap_or(&exe);
    Ok(bundle.to_string_lossy().into())
}

fn spawn_backend(app: &AppHandle) -> Result<Child, String> {
    let mut command = if cfg!(debug_assertions) {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../backend");
        let python = if cfg!(windows) { ".venv/Scripts/python.exe" } else { ".venv/bin/python" };
        let mut c = Command::new(root.join(python));
        c.args(["-m", "app.main"]).current_dir(root);
        c
    } else {
        let name = if cfg!(windows) { "cy3er-backend.exe" } else { "cy3er-backend" };
        let dir = app.path().resource_dir().map_err(|e| e.to_string())?;
        Command::new(dir.join("backend").join(name))
    };
    // Apps opened from Finder get a minimal PATH; add the usual places developer tools live.
    #[cfg(target_os = "macos")]
    {
        let home = std::env::var("HOME").unwrap_or_default();
        let path = std::env::var("PATH").unwrap_or_default();
        command.env(
            "PATH",
            format!("/opt/homebrew/bin:/usr/local/bin:{home}/.local/bin:{home}/.cargo/bin:{path}"),
        );
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let log = data_dir(app).and_then(|dir| {
        fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        fs::File::create(dir.join("service.log")).map_err(|e| e.to_string())
    })?;
    command
        .args(["--parent", &std::process::id().to_string()])
        .env("CY3ER_PORT", PORT.to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(log)
        .spawn()
        .map_err(|e| format!("Could not start the service: {e}"))
}

/// Keep the service alive, waiting longer after each quick failure.
fn supervise(app: AppHandle) {
    thread::spawn(move || {
        let mut delay = 1;
        loop {
            let state = app.state::<Backend>();
            if state.quitting.load(Ordering::SeqCst) {
                return;
            }
            let started = Instant::now();
            match spawn_backend(&app) {
                Ok(child) => *state.child.lock().unwrap() = Some(child),
                Err(error) => eprintln!("{error}"),
            }
            loop {
                thread::sleep(Duration::from_millis(500));
                let mut child = state.child.lock().unwrap();
                if !matches!(child.as_mut().map(Child::try_wait), Some(Ok(None))) {
                    *child = None;
                    break;
                }
            }
            delay = if started.elapsed() > Duration::from_secs(60) { 1 } else { (delay * 2).min(60) };
            thread::sleep(Duration::from_secs(delay));
        }
    });
}

fn show(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let was_hidden = !window.is_visible().unwrap_or(true);
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
        if was_hidden {
            let _ = app.emit("opened", ());
        }
    }
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show(app)))
        .manage(Backend::default())
        .invoke_handler(tauri::generate_handler![connection, open_url, set_compact, toggle_fullscreen, app_path])
        .setup(|app| {
            let open = MenuItem::with_id(app, "open", "Open CY3ER CAT", true, None::<&str>)?;
            let restart = MenuItem::with_id(app, "restart", "Restart service", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit CY3ER CAT", true, None::<&str>)?;
            TrayIconBuilder::with_id("main")
                .icon(app.default_window_icon().expect("bundled icon").clone())
                .tooltip("CY3ER CAT")
                .menu(&Menu::with_items(app, &[&open, &restart, &quit])?)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show(app),
                    "restart" => {
                        if let Some(child) = app.state::<Backend>().child.lock().unwrap().as_mut() {
                            let _ = child.kill(); // the supervisor starts it again
                        }
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;
            supervise(app.handle().clone());
            if !std::env::args().any(|a| a == "--background") {
                show(app.handle());
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
                let _ = window.emit("closed", ());
            }
        })
        .build(tauri::generate_context!())
        .expect("CY3ER CAT could not start")
        .run(|app, event| match event {
            RunEvent::Exit => {
                let state = app.state::<Backend>();
                state.quitting.store(true, Ordering::SeqCst);
                let child = state.child.lock().unwrap().take();
                if let Some(mut child) = child {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
            #[cfg(target_os = "macos")]
            RunEvent::Reopen { .. } => show(app),
            _ => {}
        });
}
