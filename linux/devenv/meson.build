dev_bin_dir = meson.current_build_dir()
configure_file(
  input: '../launcher.in',
  output: 'linda',
  configuration: {'PYTHON': python.full_path(), 'APPDIR': src / 'source', 'ARGUMENTS': ''},
)
configure_file(
  input: '../launcher.in',
  output: 'linda-say',
  configuration: {'PYTHON': python.full_path(), 'APPDIR': src / 'source', 'ARGUMENTS': ' say'},
)
