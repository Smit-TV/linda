dev_bin_dir = meson.current_build_dir()
foreach name, arguments : {'linda': '', 'linda-say': ' say'}
  configure_file(
    input: '../launcher.in',
    output: name,
    configuration: {'PYTHON': python.full_path(), 'APPDIR': dev_appdir, 'ARGUMENTS': arguments},
  )
endforeach
