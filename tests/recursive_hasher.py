#!/usr/bin/env python3
"""Tests for the helper to recursively calculate message digest hashes."""

import unittest

from dfimagetools import file_entry_lister
from dfimagetools import recursive_hasher

from tests import test_lib


class RecursiveHasherTest(test_lib.BaseTestCase):
    """Tests for the recursive hasher."""

    def testCalculateHashesFileEntryWithHFSPrivateData(self):
        """Tests the CalculateHashesFileEntry function with HFS+ Private Data."""
        path = self._GetTestFilePath(["hfsplus_hardlink.raw"])
        self._SkipIfPathNotExists(path)

        test_lister = file_entry_lister.FileEntryLister()
        base_path_specs = test_lister.GetBasePathSpecs(path)
        file_entries = list(test_lister.ListFileEntries(base_path_specs))

        testfile2_path = "/testdir1/testfile2"
        testfile2_hash = (
            "3c7dc62cd3afb100a48300cd0a89601c4be45724242ac89b72898913ec0a8b95"
        )
        inode_path = "/\u2400\u2400\u2400\u2400HFS+ Private Data/iNode28066921"

        test_hasher = recursive_hasher.RecursiveHasher(include_extended_attributes=True)
        hashes = {}
        for file_entry, path_segments in file_entries:
            hashes.update(
                test_hasher.CalculateHashesFileEntry(file_entry, path_segments)
            )

        self.assertEqual(
            hashes,
            {
                testfile2_path: testfile2_hash,
                inode_path: (
                    "d1e51f659ad37467acd01053341fd309ff88d4b1b88c1125eab481552f54a443"
                ),
                f"{inode_path:s}:user.myxattr": (
                    "cd42404d52ad55ccfa9aca4adc828aa5800ad9d385a0671fbcbf724118320619"
                ),
            },
        )

        test_hasher = recursive_hasher.RecursiveHasher(
            include_extended_attributes=True, skip_hfs_private_data=True
        )
        hashes = {}
        for file_entry, path_segments in file_entries:
            hashes.update(
                test_hasher.CalculateHashesFileEntry(file_entry, path_segments)
            )

        self.assertEqual(
            hashes,
            {
                testfile2_path: testfile2_hash,
                inode_path: "N/A (skipped)",
                f"{inode_path:s}:user.myxattr": "N/A (skipped)",
            },
        )


if __name__ == "__main__":
    unittest.main()
