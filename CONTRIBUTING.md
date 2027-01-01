# Contributing to Bloodsidian

## Report a bug

Check the [open issues](https://github.com/ShuhaibNC/Bloodsidian/issues) first. If you can reproduce an existing report on another platform, add your results there.

For a new report, include your Bloodsidian version or commit, operating system and the steps that trigger the problem. Show what you expected and what happened. For editing bugs, include the text before and after saving, and mention whether another app had the file open.

Use a temporary vault with made-up notes. For link bugs, keep the folder structure, accents and Markdown punctuation that trigger the issue. Leave out private notes, settings and credentials.

## Work on the code

Start from `main`. For a large change, describe the use case in an issue first so we can spot overlapping work. The [build instructions](README.md#build) cover the toolchain. The [platform workflow](.github/workflows/ports.yml) shows the Linux and macOS setup.

Run the tests from the repository root. Some tests write session settings, so use a temporary configuration folder. On Windows, run this in PowerShell with the Blood toolchain on your path.

```powershell
$previous = $env:APPDATA
try {
    $env:APPDATA = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
    blood test src
} finally {
    $env:APPDATA = $previous
}
```

On Linux or macOS, use a temporary home and configuration directory for the test process.

```sh
settings=$(mktemp -d) || exit 1
HOME="$settings" XDG_CONFIG_HOME="$settings" blood test src
```

Tests in [src/app_tests.blood](src/app_tests.blood) drive the app without opening a window. For a change that writes files, add a test that checks the bytes on disk after saving and reopening. Include a case where the file changes outside Bloodsidian.

## Open a pull request

Keep the change focused. Link the issue, explain the behavior before and after the change, and list the commands and platforms you tested. For a visible change, a screenshot with sample notes helps reviewers reproduce it.
