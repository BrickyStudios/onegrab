use onenote_parser::fs::{native_fs::NativeFs, FileSource};
use onenote_parser::{FileSystem, Parser};
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::env;
use std::io::{Error, Read};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use typed_path::{TypedPath, TypedPathBuf};

static LOG: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());

#[derive(Clone, Copy)]
struct LoggingFs;

fn typed_to_pathbuf(path: TypedPath) -> PathBuf {
    #[cfg(unix)]
    {
        use std::ffi::OsStr;
        use std::os::unix::ffi::OsStrExt;
        PathBuf::from(OsStr::from_bytes(path.as_bytes()))
    }
    #[cfg(not(unix))]
    {
        PathBuf::from(path.to_string_lossy().as_ref())
    }
}

fn path_to_typed(path: &Path) -> TypedPathBuf {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        TypedPath::unix(path.as_os_str().as_bytes()).to_path_buf()
    }
    #[cfg(not(unix))]
    {
        TypedPath::derive(&path.to_string_lossy()).to_path_buf()
    }
}

fn rel_slash_path(base_dir: &Path, path: &Path) -> Option<String> {
    let rel = path.strip_prefix(base_dir).ok()?;
    let parts: Vec<String> = rel
        .components()
        .map(|c| c.as_os_str().to_string_lossy().into_owned())
        .collect();
    Some(parts.join("/"))
}

impl FileSystem for LoggingFs {
    fn is_directory(&self, path: TypedPath) -> Result<bool, Error> {
        NativeFs {}.is_directory(path)
    }

    fn read_dir(&self, path: TypedPath) -> Result<Vec<TypedPathBuf>, Error> {
        NativeFs {}.read_dir(path)
    }

    fn read_file(&self, path: TypedPath) -> Result<Vec<u8>, Error> {
        NativeFs {}.read_file(path)
    }

    fn write_file(&self, path: TypedPath, data: &[u8]) -> Result<(), Error> {
        NativeFs {}.write_file(path, data)
    }

    fn stream_to_file(&self, path: TypedPath, reader: &mut dyn Read) -> Result<(), Error> {
        NativeFs {}.stream_to_file(path, reader)
    }

    fn make_dir(&self, path: TypedPath) -> Result<(), Error> {
        NativeFs {}.make_dir(path)
    }

    fn canonicalize(&self, path: TypedPath) -> Result<TypedPathBuf, Error> {
        NativeFs {}.canonicalize(path)
    }

    fn exists(&self, path: TypedPath) -> Result<bool, Error> {
        NativeFs {}.exists(path)
    }

    fn open_file(&self, path: TypedPath) -> Result<Arc<dyn FileSource>, Error> {
        if path
            .extension()
            .map(|ext| ext.eq_ignore_ascii_case(b"one"))
            .unwrap_or(false)
        {
            let pb = typed_to_pathbuf(path);
            if let Ok(mut log) = LOG.lock() {
                log.push(pb);
            }
        }
        NativeFs {}.open_file(path)
    }

    fn is_windows(&self) -> bool {
        NativeFs {}.is_windows()
    }
}

fn main() {
    let Some(arg) = env::args_os().nth(1) else {
        eprintln!("usage: onegrab-toc <path-to-root.onetoc2>");
        std::process::exit(2);
    };

    let abs_toc = match std::path::absolute(Path::new(&arg)) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("invalid path: {e}");
            std::process::exit(2);
        }
    };
    let Some(base_dir) = abs_toc.parent() else {
        eprintln!("path has no parent directory: {}", abs_toc.display());
        std::process::exit(2);
    };

    let toc_typed = path_to_typed(&abs_toc);
    let nb = match Parser::new_with_fs(LoggingFs).parse_notebook(toc_typed.to_path()) {
        Ok(nb) => nb,
        Err(e) => {
            eprintln!("failed to parse TOC {}: {e}", abs_toc.display());
            std::process::exit(2);
        }
    };

    let mut warnings: Vec<String> = nb
        .report()
        .warnings()
        .iter()
        .map(|w| format!("{w:?}"))
        .collect();

    let logged = {
        let mut guard = LOG.lock().unwrap_or_else(|e| e.into_inner());
        std::mem::take(&mut *guard)
    };

    let mut seen = HashSet::new();
    let mut order = Vec::new();
    let mut colors = Map::new();
    let section_parser = Parser::new();

    for full_path in logged {
        if !seen.insert(full_path.clone()) {
            continue;
        }
        let Some(rel) = rel_slash_path(base_dir, &full_path) else {
            warnings.push(format!(
                "section path outside TOC directory: {}",
                full_path.display()
            ));
            continue;
        };

        let sec_typed = path_to_typed(&full_path);
        let color_val = match section_parser.parse_section(sec_typed.to_path()) {
            Ok(sec) => match sec.color() {
                Some(c) => Value::String(format!("#{:02x}{:02x}{:02x}", c.r(), c.g(), c.b())),
                None => Value::Null,
            },
            Err(e) => {
                warnings.push(format!("{rel}: {e}"));
                Value::Null
            }
        };

        order.push(rel.clone());
        colors.insert(rel, color_val);
    }

    let out = serde_json::json!({
        "order": order,
        "colors": colors,
        "warnings": warnings,
    });
    println!("{}", serde_json::to_string(&out).expect("serialize json"));
}
