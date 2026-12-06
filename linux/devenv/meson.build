dev_bin_dir = meson.current_build_dir()
configure_file(
  input: '../launcher.in',
  output: 'linda',
  configuration: {'PYTHON': python.full_path(), 'APPDIR': dev_appdir, 'ARGUMENTS': ''},
)
configure_file(
  input: '../launcher.in',
  output: 'linda-say',
  configuration: {'PYTHON': python.full_path(), 'APPDIR': dev_appdir, 'ARGUMENTS': ' say'},
)
