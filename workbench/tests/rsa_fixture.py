"""Ephemeral fixtures for the two supported platform-specific RSA implementations."""


def key_pair():
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
    except ModuleNotFoundError:
        from Cryptodome.Hash import SHA256
        from Cryptodome.PublicKey import RSA
        from Cryptodome.Signature import pkcs1_15

        key = RSA.generate(2048)
        public = pkcs1_15.new(key.public_key())
        return key.export_key(pkcs=8), lambda sig, msg: public.verify(SHA256.new(msg), sig)

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public = key.public_key()
    return pem, lambda sig, msg: public.verify(sig, msg, padding.PKCS1v15(), hashes.SHA256())
