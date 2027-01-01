"""Shared test case."""

import contextlib
import io
import logging
import os
import runpy
import shutil
import struct
import sys
import tempfile
import unittest

import artifacts

from dfvfs.lib import errors as dfvfs_errors

from dfimagetools import file_entry_lister

# The path to top of the source tree.
PROJECT_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# The paths below are all derived from the project path directory.
# They are enumerated explicitly here so that they can be overwritten for
# compatibility with different build systems.
TEST_DATA_PATH = os.path.join(PROJECT_PATH, "test_data")


class InterruptingInput(io.StringIO):
    """Standard input that is interrupted by the user when it is read.

    Attributes:
      was_read (bool): True if a read was attempted.
    """

    def __init__(self):
        """Initializes a standard input that is interrupted by the user."""
        super().__init__()
        self.was_read = False

    def readline(self, size=-1):  # pylint: disable=invalid-name,unused-argument
        """Raises an exception instead of reading a line.

        Args:
          size (Optional[int]): maximum number of characters to read.

        Raises:
          KeyboardInterrupt: on every read.
        """
        self.was_read = True
        raise KeyboardInterrupt()


class InterruptingOutput(io.StringIO):
    """Output stream that is interrupted by the user when a text is written."""

    def __init__(self, text):
        """Initializes an output stream that is interrupted by the user.

        Args:
          text (str): text that leads to the interruption.
        """
        super().__init__()
        self._text = text

    def write(self, string):  # pylint: disable=invalid-name
        """Writes a string.

        Args:
          string (str): string to write.

        Returns:
          int: number of characters written.

        Raises:
          KeyboardInterrupt: if the string contains the text.
        """
        if self._text in string:
            raise KeyboardInterrupt()

        return super().write(string)


@contextlib.contextmanager
def ArtifactsPackageDirectory(path):
    """Lets the artifacts package appear to be located in another directory.

    This controls the contents of the data directory of the package, which contains
    the default artifact definitions.

    Args:
      path (str): path of the directory.

    Yields:
      None: nothing, the original location is restored afterwards.
    """
    original_file_path = artifacts.__file__
    artifacts.__file__ = os.path.join(path, "__init__.py")
    try:
        yield
    finally:
        artifacts.__file__ = original_file_path


@contextlib.contextmanager
def _ScriptEnvironment(argv, stdin=None, stdout=None, stderr=None):
    """Sets up the environment to run a console script in the test process.

    The command line arguments, standard streams and handlers of the root logger
    are replaced and restored afterwards.

    Args:
      argv (list[str]): command line arguments including the program name.
      stdin (Optional[file]): file-like object to use as standard input.
      stdout (Optional[io.StringIO]): standard output, where None represents a new
          stream.
      stderr (Optional[io.StringIO]): standard error, where None represents a new
          stream.

    Yields:
      tuple[io.StringIO, io.StringIO]: standard output and standard error.
    """
    stdout = stdout or io.StringIO()
    stderr = stderr or io.StringIO()

    root_logger = logging.getLogger()
    handlers = list(root_logger.handlers)
    level = root_logger.level
    original_argv = sys.argv
    original_stdin = sys.stdin

    # Without handlers logging.basicConfig() of the script writes to stderr.
    for handler in handlers:
        root_logger.removeHandler(handler)

    sys.argv = argv
    if stdin is not None:
        sys.stdin = stdin

    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            yield stdout, stderr

    finally:
        sys.argv = original_argv
        sys.stdin = original_stdin

        for handler in list(root_logger.handlers):
            root_logger.removeHandler(handler)
        for handler in handlers:
            root_logger.addHandler(handler)
        root_logger.setLevel(level)


def RunMainFunction(main_function, argv, **streams):
    """Runs the Main function of a console script in the test process.

    Args:
      main_function (function): Main function of the console script.
      argv (list[str]): command line arguments excluding the program name.
      streams (dict[str, io.StringIO]): standard streams to use, with stdin, stdout
          or stderr as key.

    Returns:
      tuple[int, str, str]: exit code, standard output and standard error.
    """
    with _ScriptEnvironment(["script", *argv], **streams) as (stdout, stderr):
        exit_code = main_function()

    return exit_code, stdout.getvalue(), stderr.getvalue()


def RunScriptAsMain(script_path, argv):
    """Runs a console script file as the __main__ module in the test process.

    Args:
      script_path (str): path of the script relative to the project path.
      argv (list[str]): command line arguments excluding the program name.

    Returns:
      tuple[int, str, str]: exit code, standard output and standard error, where
          the exit code is None if the script did not call sys.exit().
    """
    path = os.path.join(PROJECT_PATH, script_path)
    exit_code = None

    with _ScriptEnvironment([path, *argv]) as (stdout, stderr):
        try:
            runpy.run_path(path, run_name="__main__")
        except SystemExit as exception:
            exit_code = exception.code

    return exit_code, stdout.getvalue(), stderr.getvalue()


def _CreateREGFFileData(root_sub_keys):
    """Creates the data of a minimal Windows NT Registry file (REGF).

    Args:
      root_sub_keys (dict[str, tuple[dict, dict[str, str]]]): sub keys of the root
          key, where each key name maps to a tuple of its sub keys, in upper case
          sort order, and its string values.

    Returns:
      bytes: file header followed by a single hive bin.
    """
    cells = bytearray()

    def _AddCell(data):
        """Adds an allocated cell.

        Args:
          data (bytes): cell data.

        Returns:
          int: offset of the cell relative to the first hive bin.
        """
        # The hive bin header is 32 bytes and cells are 8 byte aligned. A negative
        # cell size indicates that the cell is allocated.
        offset = 32 + len(cells)
        size = (len(data) + 4 + 7) & ~7
        cells.extend(struct.pack("<i", -size))
        cells.extend(data.ljust(size - 4, b"\x00"))
        return offset

    def _AddKey(name, sub_keys, values, flags=0x0020):
        """Adds a named key (nk) with its values and sub keys.

        Args:
          name (str): name of the key.
          sub_keys (dict[str, tuple[dict, dict[str, str]]]): sub keys.
          values (dict[str, str]): string values.
          flags (Optional[int]): key flags, where the default is an ASCII name.

        Returns:
          int: offset of the named key relative to the first hive bin.
        """
        value_offsets = []
        for value_name, value in values.items():
            value_data = f"{value:s}\x00".encode("utf-16-le")
            data_offset = _AddCell(value_data)
            value_key = struct.pack(
                "<2sHIIIHH",
                b"vk",
                len(value_name),
                len(value_data),
                data_offset,
                1,  # REG_SZ
                1,  # The value name is stored as an ASCII string.
                0,
            )
            value_offsets.append(_AddCell(value_key + value_name.encode("ascii")))

        values_list_offset = 0xFFFFFFFF
        if value_offsets:
            values_list_offset = _AddCell(
                b"".join(struct.pack("<I", offset) for offset in value_offsets)
            )

        elements = []
        for sub_key_name, (sub_sub_keys, sub_values) in sub_keys.items():
            offset = _AddKey(sub_key_name, sub_sub_keys, sub_values)
            hint = sub_key_name[:4].encode("ascii")
            elements.append(struct.pack("<I4s", offset, hint))

        sub_keys_list_offset = 0xFFFFFFFF
        if elements:
            sub_keys_list_offset = _AddCell(
                struct.pack("<2sH", b"lf", len(elements)) + b"".join(elements)
            )

        named_key = struct.pack(
            "<2sHQIIIIIIIIIIIIIIIHH",
            b"nk",
            flags,
            0,  # Last written time.
            0,
            0,  # Parent key offset.
            len(elements),
            0,
            sub_keys_list_offset,
            0xFFFFFFFF,
            len(value_offsets),
            values_list_offset,
            0xFFFFFFFF,  # Security key offset.
            0xFFFFFFFF,  # Class name offset.
            0,
            0,
            0,
            0,
            0,
            len(name),
            0,
        )
        return _AddCell(named_key + name.encode("ascii"))

    # The flags of the root key are: hive entry, no delete and ASCII name.
    root_key_offset = _AddKey("ROOT", root_sub_keys, {}, flags=0x002C)

    hive_bin_size = (32 + len(cells) + 4095) & ~4095
    free_size = hive_bin_size - 32 - len(cells)
    hive_bin = b"".join(
        [
            struct.pack("<4sIIQQI", b"hbin", 0, hive_bin_size, 0, 0, 0),
            cells,
            struct.pack("<i", free_size).ljust(free_size, b"\x00"),
        ]
    )

    file_header = bytearray(4096)
    struct.pack_into(
        "<4sIIQIIIIIII",
        file_header,
        0,
        b"regf",
        1,
        1,
        0,
        1,  # Major format version.
        3,  # Minor format version.
        0,
        1,
        root_key_offset,
        hive_bin_size,
        1,
    )

    # The checksum is the XOR-32 of the first 508 bytes.
    checksum = 0
    for (value,) in struct.iter_unpack("<I", file_header[:508]):
        checksum ^= value
    struct.pack_into("<I", file_header, 508, checksum)

    return bytes(file_header) + hive_bin


def CreateWindowsArtifactsSource(path):
    """Creates a directory with a Windows directory and artifact definitions.

    The SOFTWARE Registry file defines the SystemRoot environment variable as
    "C:\\Windows", which the "TestLogs" artifact definition depends on.

    Args:
      path (str): path of an existing, empty directory.

    Returns:
      tuple[str, str]: paths of the source directory and the artifact definitions
          file.
    """
    source_path = os.path.join(path, "source")
    config_path = os.path.join(source_path, "Windows", "System32", "config")
    logs_path = os.path.join(source_path, "Windows", "Logs")
    os.makedirs(config_path)
    os.makedirs(logs_path)

    # The "App Paths" key is used to recognize the file as HKLM\Software.
    current_version = {"SystemRoot": "C:\\Windows"}
    registry_keys = {
        "Microsoft": (
            {
                "Windows": ({"CurrentVersion": ({"App Paths": ({}, {})}, {})}, {}),
                "Windows NT": ({"CurrentVersion": ({}, current_version)}, {}),
            },
            {},
        )
    }
    with open(os.path.join(config_path, "SOFTWARE"), "wb") as file_object:
        file_object.write(_CreateREGFFileData(registry_keys))

    with open(os.path.join(logs_path, "test.evtx"), "wb") as file_object:
        file_object.write(b"event log")

    definitions_path = os.path.join(path, "definitions.yaml")
    with open(definitions_path, "w", encoding="utf-8") as file_object:
        file_object.write(
            "name: TestLogs\n"
            "doc: Test file artifact definition\n"
            "sources:\n"
            "- type: FILE\n"
            "  attributes:\n"
            "    paths: ['%%environ_systemroot%%\\Logs\\*.evtx']\n"
            "    separator: '\\'\n"
        )

    return source_path, definitions_path


class BaseTestCase(unittest.TestCase):
    """The base test case."""

    # Show full diff results.
    maxDiff = None

    def _assertSubFileEntries(self, file_entry, expected_sub_file_entry_names):
        """Asserts that sub file entries match the expected names.

        Args:
          file_entry (FileEntry): file entry.
          expected_sub_file_entry_names (list[str]): expected sub file entry names.
        """
        self.assertEqual(
            file_entry.number_of_sub_file_entries, len(expected_sub_file_entry_names)
        )

        sub_file_entry_names = []
        for sub_file_entry in file_entry.sub_file_entries:
            sub_file_entry_names.append(sub_file_entry.name)

        self.assertEqual(
            sorted(sub_file_entry_names), sorted(expected_sub_file_entry_names)
        )

    def _GetTestFilePath(self, path_segments):
        """Retrieves the path of a test file in the test data directory.

        Args:
          path_segments (list[str]): path segments inside the test data directory.

        Returns:
          str: path of the test file.
        """
        # Note that we need to pass the individual path segments to os.path.join
        # and not a list.
        return os.path.join(TEST_DATA_PATH, *path_segments)

    def _SkipIfGPTImageNotSupported(self, path, has_partitions):
        """Skips the test if a GPT image is not scanned as expected.

        Not all versions of the libraries scan the GPT test images with the same
        result. Without a mediator to prompt for the partition identifiers, an image
        with multiple partitions raises a scanner error. An image without partitions
        provides no base path specifications.

        Args:
          path (str): path of the GPT image.
          has_partitions (bool): True if the image has multiple partitions.

        Raises:
          SkipTest: if the image is not scanned as expected.
        """
        try:
            base_path_specs = file_entry_lister.FileEntryLister().GetBasePathSpecs(path)
        except dfvfs_errors.ScannerError:
            base_path_specs = None

        expected_base_path_specs = None if has_partitions else []
        if base_path_specs != expected_base_path_specs:
            raise unittest.SkipTest("GPT image was not scanned as expected")

    def _SkipIfPathNotExists(self, path):
        """Skips the test if the path does not exist.

        Args:
          path (str): path of a test file.

        Raises:
          SkipTest: if the path does not exist and the test should be skipped.
        """
        if not os.path.exists(path):
            filename = os.path.basename(path)
            raise unittest.SkipTest(f"missing test file: {filename:s}")


class TempDirectory:
    """Class that implements a temporary directory."""

    def __init__(self):
        """Initializes a temporary directory."""
        super().__init__()
        self.name = ""

    def __enter__(self):
        """Make this work with the 'with' statement."""
        self.name = tempfile.mkdtemp()
        return self.name

    def __exit__(self, exception_type, value, traceback):
        """Make this work with the 'with' statement."""
        shutil.rmtree(self.name, True)
