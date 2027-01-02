#!/usr/bin/env python3
"""Tests for the extract_data_streams console script.

Unlike tests/extract_data_streams.py, which runs the script in a subprocess, these
tests run it in the test process.
"""

import hashlib
import json
import os
import shutil
import unittest

from dfimagetools.scripts import extract_data_streams

from tests import test_lib


class ExtractDataStreamsScriptTest(test_lib.BaseTestCase):
    """Tests for the extract_data_streams console script."""

    def _GetExtractedFiles(self, target_path):
        """Retrieves the files in the target directory.

        Args:
          target_path (str): path of the target directory.

        Returns:
          list[str]: sorted relative paths, with "/" as path segment separator.
        """
        relative_paths = []
        for directory_path, _, filenames in os.walk(target_path):
            for filename in filenames:
                path = os.path.join(directory_path, filename)
                relative_path = os.path.relpath(path, target_path)
                relative_paths.append(relative_path.replace(os.path.sep, "/"))

        return sorted(relative_paths)

    def _ReadHashes(self, target_path):
        """Reads the hashes.json file.

        Args:
          target_path (str): path of the target directory.

        Returns:
          list[dict[str, object]]: contents of the hashes.json file.
        """
        path = os.path.join(target_path, "hashes.json")
        with open(path, encoding="utf-8") as file_object:
            return json.load(file_object)

    def _RunMain(self, argv, **streams):
        """Runs extract_data_streams.Main().

        Args:
          argv (list[str]): command line arguments excluding the program name.
          streams (dict[str, io.StringIO]): standard streams to use, with stdin,
              stdout or stderr as key.

        Returns:
          tuple[int, str, str]: exit code, standard output and standard error.
        """
        return test_lib.RunMainFunction(extract_data_streams.Main, argv, **streams)

    def testMainInvalidArguments(self):
        """Tests Main with a missing source and missing extraction filters."""
        exit_code, output, _ = self._RunMain([])
        self.assertEqual(exit_code, 1)
        self.assertIn("Source value is missing.", output)
        self.assertIn("usage:", output)

        exit_code, output, _ = self._RunMain(["image.raw"])
        self.assertEqual(exit_code, 1)
        self.assertIn("no extraction filters were specified.", output)

    def testMainTargetPath(self):
        """Tests Main with the default and with an unusable target path."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        current_directory = os.getcwd()
        with test_lib.TempDirectory() as temp_directory:
            os.chdir(temp_directory)
            try:
                exit_code, _, _ = self._RunMain(["--path", "/testdir2/TestFile1", path])
            finally:
                os.chdir(current_directory)

            self.assertEqual(exit_code, 0)

            target_path = os.path.join(temp_directory, "ntfs.vhd.extracted")
            self.assertEqual(
                self._GetExtractedFiles(target_path),
                ["hashes.json", "p1/testdir2/TestFile1"],
            )

            file_path = os.path.join(temp_directory, "file")
            with open(file_path, "wb") as file_object:
                file_object.write(b"keep")

            exit_code, output, _ = self._RunMain(
                ["--path", "/testdir2/TestFile1", "-t", file_path, path]
            )
            self.assertEqual(exit_code, 1)
            self.assertIn("target path is not a directory.", output)
            self.assertEqual(os.path.getsize(file_path), 4)

    def testMainFileEntryFilters(self):
        """Tests Main with name and extension filters combined."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with test_lib.TempDirectory() as temp_directory:
            exit_code, _, error_output = self._RunMain(
                [
                    "--name_filter",
                    " EmptyFile , file_hardlink1",
                    "--extension_filter",
                    " DAT",
                    "-t",
                    temp_directory,
                    path,
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertIn("File entry filters:", error_output)
            self.assertIn("names: emptyfile, file_hardlink1", error_output)
            self.assertIn("extensions: dat", error_output)

            # A file needs to match only one of the filters.
            self.assertEqual(
                self._GetExtractedFiles(temp_directory),
                [
                    "hashes.json",
                    "p1/System Volume Information/WPSettings.dat",
                    "p1/emptyfile",
                    "p1/file_hardlink1",
                ],
            )

    def testMainTimeFilter(self):
        """Tests Main with multiple time filters."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with test_lib.TempDirectory() as temp_directory:
            # All file entries were created and modified after 2001 and every time
            # filter has to be satisfied, regardless of the order.
            for index, (time_filters, is_extracted) in enumerate(
                (
                    (("mtime, 2000-01-01, ", "crtime, 2001-01-01, "), True),
                    (("mtime, 2000-01-01, ", "crtime, , 2001-01-01"), False),
                    (("crtime, , 2001-01-01", "mtime, 2000-01-01, "), False),
                )
            ):
                with self.subTest(time_filters=time_filters):
                    target_path = os.path.join(temp_directory, f"target{index:d}")

                    exit_code, _, _ = self._RunMain(
                        [
                            "--time_filter",
                            time_filters[0],
                            "--time_filter",
                            time_filters[1],
                            "-t",
                            target_path,
                            path,
                        ]
                    )
                    self.assertEqual(exit_code, 0)

                    extracted_files = self._GetExtractedFiles(target_path)
                    self.assertEqual(
                        "p1/testdir2/TestFile1" in extracted_files, is_extracted
                    )
                    self.assertEqual(len(extracted_files) > 1, is_extracted)

    def testMainUnsupportedTimeFilter(self):
        """Tests Main with unsupported time filters."""
        with test_lib.TempDirectory() as temp_directory:
            for time_filter, expected_error in (
                ("mtime,2019-01-01", "is not formatted as TIME_START_END."),
                ("bogus,2019-01-01,", "with error: Unsupported time value: bogus."),
            ):
                with self.subTest(time_filter=time_filter):
                    exit_code, output, _ = self._RunMain(
                        [
                            "--time_filter",
                            time_filter,
                            "-t",
                            temp_directory,
                            "image.raw",
                        ]
                    )
                    self.assertEqual(exit_code, 1)
                    self.assertIn(expected_error, output)

            self.assertEqual(os.listdir(temp_directory), [])

    def testMainArtifactFilters(self):
        """Tests Main with artifact definitions from directories and files."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)
        definitions_path = self._GetTestFilePath(["artifacts"])
        self._SkipIfPathNotExists(definitions_path)
        definitions_file_path = self._GetTestFilePath(
            ["artifacts", "artifacts_ntfs.yaml"]
        )

        with test_lib.TempDirectory() as temp_directory:
            empty_path = os.path.join(temp_directory, "empty")
            os.mkdir(empty_path)

            argument_lists = [
                ["--artifact_definitions", definitions_path],
                ["--artifact_definitions", definitions_file_path],
            ]
            for custom_path in (definitions_path, definitions_file_path):
                argument_lists.append(
                    [
                        "--artifact_definitions",
                        empty_path,
                        "--custom_artifact_definitions",
                        custom_path,
                    ]
                )

            for index, arguments in enumerate(argument_lists):
                with self.subTest(arguments=arguments):
                    target_path = os.path.join(temp_directory, f"target{index:d}")

                    exit_code, _, _ = self._RunMain(
                        [
                            "--artifact_filters",
                            "TestNtfsHardlinks",
                            *arguments,
                            "--include_duplicates",
                            "--no_hashes",
                            "-t",
                            target_path,
                            path,
                        ]
                    )
                    self.assertEqual(exit_code, 0)
                    self.assertEqual(
                        self._GetExtractedFiles(target_path),
                        ["p1/file_hardlink1", "p1/testdir1/testfile1"],
                    )

    def testMainArtifactFiltersWithoutFindSpecs(self):
        """Tests Main with artifact filters that generate no find specifications."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with test_lib.TempDirectory() as temp_directory:
            missing_path = os.path.join(temp_directory, "missing")

            # Definitions paths that do not exist are ignored.
            exit_code, output, _ = self._RunMain(
                [
                    "--artifact_filters",
                    "TestNtfsTestDir2",
                    "--artifact_definitions",
                    missing_path,
                    "--custom_artifact_definitions",
                    missing_path,
                    "-t",
                    temp_directory,
                    path,
                ]
            )
            self.assertEqual(exit_code, 1)
            self.assertIn("no corresponding find specifications", output)
            self.assertEqual(self._ReadHashes(temp_directory), [])

    def testMainArtifactFiltersWithWindowsDirectory(self):
        """Tests Main with environment variables from the Windows Registry."""
        with test_lib.TempDirectory() as temp_directory:
            source_path, definitions_path = test_lib.CreateWindowsArtifactsSource(
                temp_directory
            )
            target_path = os.path.join(temp_directory, "target")

            exit_code, _, _ = self._RunMain(
                [
                    "--artifact_filters",
                    "TestLogs",
                    "--artifact_definitions",
                    definitions_path,
                    "-t",
                    target_path,
                    source_path,
                ]
            )
            self.assertEqual(exit_code, 0)

            extracted_files = self._GetExtractedFiles(target_path)
            self.assertEqual(len(extracted_files), 2)
            self.assertIn("hashes.json", extracted_files)

            # The extracted path starts with the path of the temporary directory, such
            # as "C_/Users" on Windows, which can sort before or after "hashes.json".
            extracted_files.remove("hashes.json")
            self.assertTrue(
                extracted_files[0].endswith("/Windows/Logs/test.evtx"),
                extracted_files[0],
            )

            hashes = self._ReadHashes(target_path)
            self.assertEqual(len(hashes), 1)
            self.assertEqual(
                hashes[0]["sha256"], hashlib.sha256(b"event log").hexdigest()
            )

            extracted_path = os.path.join(target_path, extracted_files[0])
            with open(extracted_path, "rb") as file_object:
                self.assertEqual(file_object.read(), b"event log")

    def testMainDefaultArtifactDefinitions(self):
        """Tests Main with the definitions of the artifacts package."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)
        definitions_file_path = self._GetTestFilePath(
            ["artifacts", "artifacts_ntfs.yaml"]
        )
        self._SkipIfPathNotExists(definitions_file_path)

        with test_lib.TempDirectory() as temp_directory:
            data_path = os.path.join(temp_directory, "data")
            os.mkdir(data_path)
            shutil.copy(definitions_file_path, data_path)

            target_path = os.path.join(temp_directory, "target")
            with test_lib.ArtifactsPackageDirectory(temp_directory):
                exit_code, _, _ = self._RunMain(
                    ["--artifact_filters", "TestNtfsTestDir2", "-t", target_path, path]
                )

            self.assertEqual(exit_code, 0)
            self.assertIn("p1/testdir2/TestFile1", self._GetExtractedFiles(target_path))

    def testMainWithoutDefaultArtifactDefinitions(self):
        """Tests Main without the definitions of the artifacts package."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)
        definitions_file_path = self._GetTestFilePath(
            ["artifacts", "artifacts_ntfs.yaml"]
        )
        self._SkipIfPathNotExists(definitions_file_path)

        # Without package data the system-wide definitions are used.
        if os.path.exists(os.path.join("/", "usr", "share", "artifacts")):
            self.skipTest("system-wide artifact definitions exist")

        with test_lib.TempDirectory() as temp_directory:
            target_path = os.path.join(temp_directory, "target")
            arguments = [
                "--artifact_filters",
                "TestNtfsTestDir2",
                "-t",
                target_path,
                path,
            ]
            with test_lib.ArtifactsPackageDirectory(temp_directory):
                exit_code, output, _ = self._RunMain(arguments)
                self.assertEqual(exit_code, 1)
                self.assertIn("no paths to artifact definitions were provided.", output)
                self.assertFalse(os.path.exists(target_path))

                exit_code, _, _ = self._RunMain(
                    ["--custom_artifact_definitions", definitions_file_path] + arguments
                )

            self.assertEqual(exit_code, 0)
            self.assertIn("p1/testdir2/TestFile1", self._GetExtractedFiles(target_path))

    def testMainPathFilterOverridesPartitions(self):
        """Tests Main with a partition in both the path filter and --partitions."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with test_lib.TempDirectory() as temp_directory:
            exit_code, output, _ = self._RunMain(
                [
                    "--path",
                    "/p1/testdir2/TestFile1",
                    "--partitions",
                    "2",
                    "-t",
                    temp_directory,
                    path,
                ],
                # Fail instead of waiting at a partition identifier prompt.
                stdin=test_lib.InterruptingInput(),
            )
            self.assertEqual(exit_code, 0)
            self.assertIn("[WARNING] partition specified in path filter", output)
            self.assertEqual(
                self._GetExtractedFiles(temp_directory),
                ["hashes.json", "p1/testdir2/TestFile1"],
            )

    def testMainDuplicatesAndExistingDestination(self):
        """Tests Main with duplicate data streams and existing destination files."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)
        definitions_path = self._GetTestFilePath(["artifacts"])
        self._SkipIfPathNotExists(definitions_path)

        with test_lib.TempDirectory() as temp_directory:
            arguments = [
                "--artifact_filters",
                "TestNtfsHardlinks",
                "--artifact_definitions",
                definitions_path,
                "-t",
                temp_directory,
                path,
            ]
            exit_code, _, error_output = self._RunMain(arguments)
            self.assertEqual(exit_code, 0)
            self.assertIn("skipped: duplicate of", error_output)

            extracted_files = self._GetExtractedFiles(temp_directory)
            self.assertEqual(len(extracted_files), 2)

            hashes = self._ReadHashes(temp_directory)
            self.assertEqual(len(hashes), 1)
            self.assertEqual(
                sorted(hashes[0]["paths"]),
                [
                    os.path.join("p1", "file_hardlink1"),
                    os.path.join("p1", "testdir1", "testfile1"),
                ],
            )

            # Mark the extracted file, to check that it is not overwritten.
            extracted_path = os.path.join(temp_directory, extracted_files[1])
            with open(extracted_path, "wb") as file_object:
                file_object.write(b"keep")

            exit_code, _, error_output = self._RunMain(
                ["--include_duplicates"] + arguments
            )
            self.assertEqual(exit_code, 0)
            self.assertIn("skipped: destination file already exists:", error_output)
            self.assertNotIn("skipped: duplicate of", error_output)
            self.assertEqual(
                self._GetExtractedFiles(temp_directory),
                ["hashes.json", "p1/file_hardlink1", "p1/testdir1/testfile1"],
            )
            with open(extracted_path, "rb") as file_object:
                self.assertEqual(file_object.read(), b"keep")

    def testMainIncludeDuplicates(self):
        """Tests Main with duplicate data streams that are included."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)
        definitions_path = self._GetTestFilePath(["artifacts"])
        self._SkipIfPathNotExists(definitions_path)

        with test_lib.TempDirectory() as temp_directory:
            exit_code, _, _ = self._RunMain(
                [
                    "--artifact_filters",
                    "TestNtfsHardlinks",
                    "--artifact_definitions",
                    definitions_path,
                    "--include_duplicates",
                    "-t",
                    temp_directory,
                    path,
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertEqual(
                self._GetExtractedFiles(temp_directory),
                ["hashes.json", "p1/file_hardlink1", "p1/testdir1/testfile1"],
            )
            # Both files have the same contents and therefore share a hash.
            hashes = self._ReadHashes(temp_directory)
            self.assertEqual(len(hashes), 1)
            self.assertEqual(len(hashes[0]["paths"]), 2)

    def testMainPathOutsideTarget(self):
        """Tests Main when a symbolic link leads outside of the target path."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with test_lib.TempDirectory() as temp_directory:
            target_path = os.path.join(temp_directory, "target")
            outside_path = os.path.join(temp_directory, "outside")
            os.mkdir(target_path)
            os.mkdir(outside_path)
            try:
                os.symlink(
                    outside_path,
                    os.path.join(target_path, "p1"),
                    target_is_directory=True,
                )
            except (NotImplementedError, OSError):
                self.skipTest("unable to create a symbolic link")

            exit_code, _, error_output = self._RunMain(
                ["--path", "/p1/testdir2/TestFile1", "-t", target_path, path]
            )
            self.assertEqual(exit_code, 0)
            self.assertIn("is not within target path", error_output)
            self.assertEqual(os.listdir(outside_path), [])
            self.assertEqual(self._ReadHashes(target_path), [])

    def testMainUnreadableDataStream(self):
        """Tests Main with a data stream that cannot be read.

        The test image is a copy of ntfs.vhd in which the data run of the file
        "testdir1/compressed1" refers to a cluster outside of the volume.
        """
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with open(path, "rb") as file_object:
            image_data = bytearray(file_object.read())

        # Data run: 3 clusters starting at cluster number 0x02e6, changed to 0x7fff.
        self.assertEqual(image_data[2705744:2705748], b"\x21\x03\xe6\x02")
        image_data[2705744:2705748] = b"\x21\x03\xff\x7f"

        with test_lib.TempDirectory() as temp_directory:
            image_path = os.path.join(temp_directory, "damaged.vhd")
            with open(image_path, "wb") as file_object:
                file_object.write(image_data)

            target_path = os.path.join(temp_directory, "target")
            arguments = [
                "--name_filter",
                "compressed1,emptyfile",
                "-t",
                target_path,
                image_path,
            ]

            # Reading fails while calculating the hash: nothing is written.
            exit_code, _, error_output = self._RunMain(arguments)
            self.assertEqual(exit_code, 0)
            self.assertIn("/p1/testdir1/compressed1 skipped: ", error_output)
            self.assertEqual(
                self._GetExtractedFiles(target_path), ["hashes.json", "p1/emptyfile"]
            )
            hashes = self._ReadHashes(target_path)
            self.assertEqual(
                [entry["paths"] for entry in hashes],
                [[os.path.join("p1", "emptyfile")]],
            )

            shutil.rmtree(target_path)

            # Without hashing, reading fails while writing the data stream.
            exit_code, _, error_output = self._RunMain(
                ["--no_hashes", "--include_duplicates"] + arguments
            )
            self.assertEqual(exit_code, 0)
            self.assertIn("Extracting: /p1/testdir1/compressed1 to: ", error_output)
            self.assertIn("/p1/testdir1/compressed1 skipped: ", error_output)
            self.assertIn("p1/emptyfile", self._GetExtractedFiles(target_path))

    def testMainNoBasePathSpecs(self):
        """Tests Main when no supported file system is found."""
        path = self._GetTestFilePath(["gpt.raw"])
        self._SkipIfPathNotExists(path)
        self._SkipIfGPTImageNotSupported(path, has_partitions=False)

        with test_lib.TempDirectory() as temp_directory:
            exit_code, output, _ = self._RunMain(
                ["--name_filter", "file", "-t", temp_directory, path]
            )
            self.assertEqual(exit_code, 1)
            self.assertIn("No supported file system found in source.", output)
            self.assertEqual(os.listdir(temp_directory), [])

    def testMainScannerError(self):
        """Tests Main with a source that does not exist."""
        with test_lib.TempDirectory() as temp_directory:
            path = os.path.join(temp_directory, "missing.raw")
            target_path = os.path.join(temp_directory, "target")

            exit_code, _, error_output = self._RunMain(
                ["--name_filter", "file", "-t", target_path, path]
            )
            self.assertEqual(exit_code, 1)
            self.assertIn(
                f"[ERROR] No such device, file or directory: {path:s}", error_output
            )
            self.assertEqual(os.listdir(target_path), [])

    def testMainUserAbort(self):
        """Tests Main when aborted at the partition identifier prompt."""
        path = self._GetTestFilePath(["gpt2.raw"])
        self._SkipIfPathNotExists(path)
        self._SkipIfGPTImageNotSupported(path, has_partitions=True)

        stdin = test_lib.InterruptingInput()
        with test_lib.TempDirectory() as temp_directory:
            exit_code, _, error_output = self._RunMain(
                ["--name_filter", "file", "-t", temp_directory, path], stdin=stdin
            )
            self.assertTrue(stdin.was_read)
            self.assertEqual(exit_code, 1)
            self.assertIn("Aborted by user.", error_output)
            self.assertEqual(os.listdir(temp_directory), [])

    def testMainUserAbortWhileExtracting(self):
        """Tests Main when aborted while data streams are extracted."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        with test_lib.TempDirectory() as temp_directory:
            exit_code, _, error_output = self._RunMain(
                ["--path", "/testdir2/TestFile1", "-t", temp_directory, path],
                stderr=test_lib.InterruptingOutput("Extracting: "),
            )
            self.assertEqual(exit_code, 1)
            self.assertIn("Aborted by user.", error_output)
            self.assertEqual(os.listdir(temp_directory), [])

    def testRunAsScript(self):
        """Tests running the script as the __main__ module."""
        script_path = os.path.join("dfimagetools", "scripts", "extract_data_streams.py")

        exit_code, output, _ = test_lib.RunScriptAsMain(script_path, [])
        self.assertEqual(exit_code, 1)
        self.assertIn("Source value is missing.", output)


if __name__ == "__main__":
    unittest.main()
