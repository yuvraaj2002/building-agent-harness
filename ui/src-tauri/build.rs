fn main() {
    // Rebuild the embedded app icons when generated assets change.
    println!("cargo:rerun-if-changed=icons");
    tauri_build::build()
}
