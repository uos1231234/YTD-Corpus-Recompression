# YCR1 format

All integers in the binary layout are unsigned little endian. There is no
filesystem extraction, path traversal or automatic naming based on metadata.

| Field | Layout |
| --- | --- |
| Magic | four bytes `YCR1` |
| Codec | one byte, value 3 |
| Metadata length | uint32 |
| Metadata | exactly that many bytes of gzip-compressed JSON |
| Frames | zero or more frames ending at EOF |

A frame consists of a uint32 decoded length, a uint32 encoded length, 32
bytes of SHA-256 of the encoded payload and the encoded payload itself.
Decoded length is 1 through 16 MiB. The decoder accepts at most 32 MiB of
encoded data per frame. Each frame starts a fresh PPMd variant I model of
order 6 with 64 MiB, using the PyPPMd default restart policy. The writer
feeds chunks of at most 8192 bytes without resetting state, then flushes.
A zero-length input has no frames.

## Metadata

Binary fields in the JSON use standard padded Base64. The top-level object
contains the original gzip file's lowercase hexadecimal `sha256`, the runtime
`zlib` version, the Base64 gzip header `outer`, compression `level`, Boolean
`sync`, and `size` in bytes of the outer uncompressed stream. The header
includes the terminating NUL when FNAME is present.

Without `members`, the concatenated decoded frames are the complete outer
uncompressed stream. For nested archives, `members` is an array in tar order.
Each entry has five elements:

```text
[base64_gap, base64_gzip_header, decoded_byte_count, level, sync]
```

Pass each gap through unchanged. It starts at the end of the preceding
compressed member, or the beginning of the tar for the first member. Rebuild
the member from exactly the next decoded_byte_count bytes. Append the decoded
Base64 `suffix` after the final compressed member. The result is the input for
the outer gzip layer.

For each gzip layer, emit the recorded header followed by raw zlib DEFLATE
with window bits -15 and default strategy. When sync is true, emit a
Z_SYNC_FLUSH before Z_FINISH. Append CRC32 of the uncompressed bytes and
the byte count modulo 2^32 as two uint32 values. Reject unused or missing
payload bytes and any mismatch with the original compressed file digest.

## Earlier experimental archives

The reader also accepts the PPMd subset of `ICR1` (codec 3). Those frames
have no 32-byte checksum, and the original nested format omits outer size
and sync. The latter defaults to false. The same final SHA-256 check applies.
No command produces the legacy layout.
