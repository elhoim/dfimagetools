#!/usr/bin/env python3
"""Tests for the helper to generating bodyfile entries."""

import hashlib
import io
import unittest

from dfvfs.lib import definitions as dfvfs_definitions
from dfvfs.resolver import resolver
from dfvfs.path import factory as path_spec_factory

from dfimagetools import bodyfile
from dfimagetools import file_entry_lister

from tests import test_lib


class TestErrorFileObject:
    """File-like object that raises an error on read."""

    # pylint: disable=invalid-name,unused-argument

    def read(self, size=None):
        """Raises an error to simulate corruption.

        Args:
          size (Optional[int]): number of bytes to read.

        Raises:
          OSError: always, for testing.
        """
        raise OSError("raised for testing purposes.")


class TestFileEntry:
    """File entry with a single data stream for testing.

    Attributes:
      name (str): name.
      path_spec (dfvfs.PathSpec): path specification.
      type_indicator (str): type indicator.
    """

    def __init__(self, name, data_stream_name, file_object):
        """Initializes a file entry.

        Args:
          name (str): name.
          data_stream_name (str): name of the data stream.
          file_object (object): file-like object of the data stream.
        """
        super().__init__()
        self._data_stream_name = data_stream_name
        self._file_object = file_object
        self.name = name
        self.path_spec = path_spec_factory.Factory.NewPathSpec(
            dfvfs_definitions.TYPE_INDICATOR_OS, location=f"/{name:s}"
        )
        self.type_indicator = dfvfs_definitions.TYPE_INDICATOR_NTFS

    def GetFileObject(self, data_stream_name=""):
        """Retrieves a file-like object of a specific data stream.

        Args:
          data_stream_name (Optional[str]): name of the data stream.

        Returns:
          object: file-like object or None if not available.
        """
        if data_stream_name != self._data_stream_name:
            return None

        return self._file_object

    def HasDataStream(self, name):
        """Determines if the file entry has specific data stream.

        Args:
          name (str): name of the data stream.

        Returns:
          bool: True if the file entry has the data stream.
        """
        return name == self._data_stream_name


class BodyfileGeneratorTest(test_lib.BaseTestCase):
    """Tests for the bodyfile generator."""

    # pylint: disable=protected-access

    def testCalculateMD5(self):
        """Tests the _CalculateMD5 function."""
        test_bodyfile_generator = bodyfile.BodyfileGenerator(calculate_md5=True)
        setattr(test_bodyfile_generator, "_READ_BUFFER_SIZE", 4)

        data = b"data larger than the read buffer"
        file_entry = TestFileEntry("file", "", io.BytesIO(data))

        md5_string = test_bodyfile_generator._CalculateMD5(file_entry, "")
        self.assertEqual(md5_string, hashlib.md5(data).hexdigest())

        md5_string = test_bodyfile_generator._CalculateMD5(file_entry, "bogus")
        self.assertIsNone(md5_string)

    def testGetMD5String(self):
        """Tests the _GetMD5String function."""
        no_md5_string = "00000000000000000000000000000000"

        file_entry = TestFileEntry("file", "", TestErrorFileObject())

        # Without calculate_md5 the data stream should not be read.
        for calculate_md5, use_original_md5, expected_md5_string in (
            (False, False, "N/A (skipped)"),
            (False, True, "0"),
            (True, False, "N/A (error)"),
            (True, True, no_md5_string),
        ):
            test_bodyfile_generator = bodyfile.BodyfileGenerator(
                calculate_md5=calculate_md5, use_original_md5=use_original_md5
            )
            md5_string = test_bodyfile_generator._GetMD5String(file_entry, "")
            self.assertEqual(md5_string, expected_md5_string)

        file_entry = TestFileEntry("$BadClus", "$Bad", TestErrorFileObject())

        for use_original_md5, expected_md5_string in (
            (False, "N/A (skipped)"),
            (True, no_md5_string),
        ):
            test_bodyfile_generator = bodyfile.BodyfileGenerator(
                calculate_md5=True, use_original_md5=use_original_md5
            )
            # Test with a data stream that is skipped.
            md5_string = test_bodyfile_generator._GetMD5String(file_entry, "$Bad")
            self.assertEqual(md5_string, expected_md5_string)

            # Test with a data stream that does not exist.
            md5_string = test_bodyfile_generator._GetMD5String(file_entry, "")
            self.assertEqual(md5_string, expected_md5_string)

    def testGetModeString(self):
        """Tests the _GetModeString function."""
        test_bodyfile_generator = bodyfile.BodyfileGenerator()

        mode_string = test_bodyfile_generator._GetModeString(0)
        self.assertEqual(mode_string, "----------")

        mode_string = test_bodyfile_generator._GetModeString(0o777)
        self.assertEqual(mode_string, "-rwxrwxrwx")

        mode_string = test_bodyfile_generator._GetModeString(0x1000)
        self.assertEqual(mode_string, "p---------")

        mode_string = test_bodyfile_generator._GetModeString(0x2000)
        self.assertEqual(mode_string, "c---------")

        mode_string = test_bodyfile_generator._GetModeString(0x4000)
        self.assertEqual(mode_string, "d---------")

        mode_string = test_bodyfile_generator._GetModeString(0x6000)
        self.assertEqual(mode_string, "b---------")

        mode_string = test_bodyfile_generator._GetModeString(0xA000)
        self.assertEqual(mode_string, "l---------")

        mode_string = test_bodyfile_generator._GetModeString(0xC000)
        self.assertEqual(mode_string, "s---------")

    def testGetEntries(self):
        """Tests the GetEntries function."""
        path = self._GetTestFilePath(["image.qcow2"])
        self._SkipIfPathNotExists(path)

        path_spec = path_spec_factory.Factory.NewPathSpec(
            dfvfs_definitions.TYPE_INDICATOR_OS, location=path
        )
        path_spec = path_spec_factory.Factory.NewPathSpec(
            dfvfs_definitions.TYPE_INDICATOR_QCOW, parent=path_spec
        )
        path_spec = path_spec_factory.Factory.NewPathSpec(
            dfvfs_definitions.TYPE_INDICATOR_TSK,
            location="/passwords.txt",
            parent=path_spec,
        )
        file_system = resolver.Resolver.OpenFileSystem(path_spec)
        file_entry = resolver.Resolver.OpenFileEntry(path_spec)

        test_lister = file_entry_lister.FileEntryLister()
        file_entries = list(test_lister._ListFileEntry(file_system, file_entry, [""]))

        self.assertEqual(len(file_entries), 1)

        test_bodyfile_generator = bodyfile.BodyfileGenerator()

        expected_bodyfile_entry = (
            "N/A (skipped)|/passwords.txt|15|-r--------|151107|5000|116|1337961653|"
            "1337961653|1337961663|"
        )
        bodyfile_entries = list(test_bodyfile_generator.GetEntries(*file_entries[0]))
        self.assertEqual(len(bodyfile_entries), 1)
        self.assertEqual(bodyfile_entries[0], expected_bodyfile_entry)

        test_bodyfile_generator = bodyfile.BodyfileGenerator(use_original_md5=True)

        expected_bodyfile_entry = (
            "0|/passwords.txt|15|-r--------|151107|5000|116|1337961653|"
            "1337961653|1337961663|"
        )
        bodyfile_entries = list(test_bodyfile_generator.GetEntries(*file_entries[0]))
        self.assertEqual(len(bodyfile_entries), 1)
        self.assertEqual(bodyfile_entries[0], expected_bodyfile_entry)

        test_bodyfile_generator = bodyfile.BodyfileGenerator(calculate_md5=True)

        expected_bodyfile_entry = (
            "39cb097008d17660abd0539891a672af|/passwords.txt|15|-r--------|151107|"
            "5000|116|1337961653|1337961653|1337961663|"
        )
        bodyfile_entries = list(test_bodyfile_generator.GetEntries(*file_entries[0]))
        self.assertEqual(len(bodyfile_entries), 1)
        self.assertEqual(bodyfile_entries[0], expected_bodyfile_entry)

    def testGetEntriesWithMD5AndNTFSImage(self):
        """Tests the GetEntries function with MD5 calculation and a NTFS image."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        test_lister = file_entry_lister.FileEntryLister()
        base_path_specs = test_lister.GetBasePathSpecs(path)

        test_bodyfile_generator = bodyfile.BodyfileGenerator(calculate_md5=True)

        md5_strings = {}
        for file_entry, path_segments in test_lister.ListFileEntries(base_path_specs):
            for bodyfile_entry in test_bodyfile_generator.GetEntries(
                file_entry, path_segments
            ):
                md5_string, name, _ = bodyfile_entry.split("|", maxsplit=2)
                md5_strings[name] = md5_string

        self.assertEqual(len(md5_strings), 89)

        for name, expected_md5_string in (
            ("/p1/$BadClus:$Bad", "N/A (skipped)"),
            ("/p1/directory_ads1", "N/A (skipped)"),
            ("/p1/directory_ads1:myads", "56e472afd7464f5bd5595ee6ab7261a5"),
            ("/p1/file_ads1", "d41d8cd98f00b204e9800998ecf8427e"),
            ("/p1/file_ads1:myads", "fac5eb639eff7b9b8e4e52b4bea99373"),
            ("/p1/file_ads1 ($FILE_NAME)", "d41d8cd98f00b204e9800998ecf8427e"),
            ("/p1/testdir1/testfile1", "56ce189e6d3b85242b9eac3dbd06c5c6"),
        ):
            self.assertEqual(md5_strings[name], expected_md5_string)

    def testGetEntriesWithNTFSImage(self):
        """Tests the GetEntries function with a NTFS image."""
        path = self._GetTestFilePath(["ntfs.vhd"])
        self._SkipIfPathNotExists(path)

        bodyfile_path = self._GetTestFilePath(["ntfs.vhd.bodyfile"])
        self._SkipIfPathNotExists(bodyfile_path)

        test_lister = file_entry_lister.FileEntryLister()
        base_path_specs = test_lister.GetBasePathSpecs(path)
        file_entries = list(test_lister.ListFileEntries(base_path_specs))

        self.assertEqual(len(file_entries), 40)

        test_bodyfile_generator = bodyfile.BodyfileGenerator(use_original_md5=True)

        bodyfile_entries = []
        for file_entry, path_segments in file_entries:
            for bodyfile_entry in test_bodyfile_generator.GetEntries(
                file_entry, path_segments
            ):
                bodyfile_entries.append(bodyfile_entry)

        self.assertEqual(len(bodyfile_entries), 89)

        with open(bodyfile_path, "r", encoding="utf-8") as file_object:
            expected_bodyfile_entries = [
                entry for entry in file_object.read().split("\n") if entry
            ]

        self.assertEqual(len(bodyfile_entries), len(expected_bodyfile_entries))
        self.assertEqual(bodyfile_entries, expected_bodyfile_entries)


if __name__ == "__main__":
    unittest.main()
