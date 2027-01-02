#!/usr/bin/env python3
"""Tests for the list_file_entries console script.

Unlike tests/list_file_entries.py, which runs the script in a subprocess, these
tests run it in the test process.
"""

import os
import shutil
import unittest

from dfimagetools.scripts import list_file_entries

from tests import test_lib


class ListFileEntriesScriptTest(test_lib.BaseTestCase):
    """Tests for the list_file_entries console script."""

    def _GetBodyfileNames(self, output):
        """Retrieves the names of the bodyfile entries in the output.

        Args:
          output (str): output of the script.

        Returns:
          list[str]: name values of the bodyfile entries.
        """
        return [line.split("|")[1] for line in output.splitlines() if "|" in line]

    def _RunMain(self, argv, **streams):
        """Runs list_file_entries.Main().

        Args:
          argv (list[str]): command line arguments excluding the program name.
          streams (dict[str, io.StringIO]): standard streams to use, with stdin,
              stdout or stderr as key.

        Returns:
          tuple[int, str, str]: exit code, standard output and standard error.
        """
        return test_lib.RunMainFunction(list_file_entries.Main, argv, **streams)

    def testMainInvalidArguments(self):
        """Tests Main with a missing source and an unsupported output format."""
        exit_code, output, _ = self._RunMain([])
        self.assertEqual(exit_code, 1)
        self.assertIn("Source value is missing.", output)
        self.assertIn("usage:", output)

        exit_code, output, _ = self._RunMain(["--output_format", "csv", "image.raw"])
        self.assertEqual(exit_code, 1)
        self.assertIn("Unsupported output format: csv.", output)
        self.assertIn("usage:", output)

    def testMainListFileEntries(self):
        """Tests Main when listing all file entries."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        exit_code, output, _ = self._RunMain(["--use_original_md5", path])
        self.assertEqual(exit_code, 0)

        lines = output.splitlines()
        self.assertEqual(lines[0], "# extended bodyfile 3 format")

        names = self._GetBodyfileNames(output)
        self.assertIn("/p1/testdir2/TestFile1", names)
        self.assertIn("/p1/file_ads1:myads", names)
        self.assertTrue(
            all(line.startswith("0|") for line in lines if "|" in line), output
        )

    def testMainArtifactFilters(self):
        """Tests Main with artifact filters and custom artifact definitions."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)
        definitions_path = self._GetTestFilePath(["artifacts"])
        self._SkipIfPathNotExists(definitions_path)
        definitions_file_path = self._GetTestFilePath(
            ["artifacts", "artifacts_ntfs.yaml"]
        )

        argument_lists = [
            ["--artifact_definitions", definitions_path],
            ["--artifact_definitions", definitions_file_path],
        ]
        with test_lib.TempDirectory() as temp_directory:
            # An empty directory provides no definitions, hence the custom ones
            # are the only source of the definition.
            for custom_path in (definitions_path, definitions_file_path):
                argument_lists.append(
                    [
                        "--artifact_definitions",
                        temp_directory,
                        "--custom_artifact_definitions",
                        custom_path,
                    ]
                )

            for arguments in argument_lists:
                with self.subTest(arguments=arguments):
                    exit_code, output, _ = self._RunMain(
                        ["--artifact_filters", "TestNtfsTestDir2", *arguments, path]
                    )
                    self.assertEqual(exit_code, 0)

                    names = self._GetBodyfileNames(output)
                    self.assertEqual(
                        set(names),
                        {
                            "/p1/testdir2/TestFile1",
                            "/p1/testdir2/TestFile1 ($FILE_NAME)",
                            "/p1/testdir2/testfile1",
                            "/p1/testdir2/testfile1 ($FILE_NAME)",
                        },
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
                    path,
                ]
            )

        self.assertEqual(exit_code, 1)
        self.assertIn("no corresponding file system find specifications", output)
        self.assertNotIn("# extended bodyfile 3 format", output)

    def testMainArtifactFiltersWithWindowsDirectory(self):
        """Tests Main with environment variables from the Windows Registry."""
        with test_lib.TempDirectory() as temp_directory:
            source_path, definitions_path = test_lib.CreateWindowsArtifactsSource(
                temp_directory
            )
            exit_code, output, _ = self._RunMain(
                [
                    "--artifact_filters",
                    "TestLogs",
                    "--artifact_definitions",
                    definitions_path,
                    source_path,
                ]
            )

        self.assertEqual(exit_code, 0)

        names = self._GetBodyfileNames(output)
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].endswith("/Windows/Logs/test.evtx"), names[0])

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

            with test_lib.ArtifactsPackageDirectory(temp_directory):
                exit_code, output, _ = self._RunMain(
                    ["--artifact_filters", "TestNtfsTestDir2", path]
                )

        self.assertEqual(exit_code, 0)
        self.assertIn("/p1/testdir2/TestFile1", self._GetBodyfileNames(output))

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

        arguments = ["--artifact_filters", "TestNtfsTestDir2", path]
        with test_lib.TempDirectory() as temp_directory:
            with test_lib.ArtifactsPackageDirectory(temp_directory):
                exit_code, output, _ = self._RunMain(arguments)
                self.assertEqual(exit_code, 1)
                self.assertIn("no paths to artifact definitions were provided.", output)

                exit_code, output, _ = self._RunMain(
                    ["--custom_artifact_definitions", definitions_file_path] + arguments
                )

        self.assertEqual(exit_code, 0)
        self.assertIn("/p1/testdir2/TestFile1", self._GetBodyfileNames(output))

    def testMainNoBasePathSpecs(self):
        """Tests Main when no supported file system is found."""
        path = self._GetTestFilePath(["gpt.raw"])
        self._SkipIfPathNotExists(path)
        self._SkipIfGPTImageNotSupported(path, has_partitions=False)

        exit_code, output, _ = self._RunMain([path])
        self.assertEqual(exit_code, 1)
        self.assertIn("No supported file system found in source.", output)

    def testMainScannerError(self):
        """Tests Main with a source that does not exist."""
        with test_lib.TempDirectory() as temp_directory:
            path = os.path.join(temp_directory, "missing.raw")
            exit_code, output, error_output = self._RunMain([path])

        self.assertEqual(exit_code, 1)
        self.assertIn(
            f"[ERROR] No such device, file or directory: {path:s}", error_output
        )
        self.assertNotIn("# extended bodyfile 3 format", output)

    def testMainUserAbort(self):
        """Tests Main when aborted at the partition identifier prompt."""
        path = self._GetTestFilePath(["gpt2.raw"])
        self._SkipIfPathNotExists(path)
        self._SkipIfGPTImageNotSupported(path, has_partitions=True)

        stdin = test_lib.InterruptingInput()
        exit_code, _, error_output = self._RunMain([path], stdin=stdin)
        self.assertTrue(stdin.was_read)
        self.assertEqual(exit_code, 1)
        self.assertIn("Aborted by user.", error_output)

    def testMainUserAbortWhileListing(self):
        """Tests Main when aborted while file entries are listed."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        exit_code, output, error_output = self._RunMain(
            [path], stdout=test_lib.InterruptingOutput("/p1/testdir2")
        )
        self.assertEqual(exit_code, 1)
        self.assertIn("Aborted by user.", error_output)
        self.assertIn("/p1/testdir1", output)

    def testRunAsScript(self):
        """Tests running the script as the __main__ module."""
        script_path = os.path.join("dfimagetools", "scripts", "list_file_entries.py")

        exit_code, output, _ = test_lib.RunScriptAsMain(script_path, [])
        self.assertEqual(exit_code, 1)
        self.assertIn("Source value is missing.", output)


if __name__ == "__main__":
    unittest.main()
