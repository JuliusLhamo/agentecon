// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Julius Lhamo Landes (Amortia)
pragma solidity ^0.8.26;

/// @notice Minimal ERC-20 interface for USDC / stablecoin settlement channels.
interface IERC20Minimal {
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 value) external returns (bool);
    function transferFrom(address from, address to, uint256 value) external returns (bool);
}

/// @notice Minimal ERC-1271 smart-contract wallet signature verification interface.
interface IERC1271 {
    function isValidSignature(bytes32 hash, bytes calldata signature) external view returns (bytes4);
}

/// @title EscrowBatchSettlement
/// @notice Hybrid cumulative payment channels with multi-client EIP-712 batch settlement
/// for both native ETH and ERC-20 stablecoins (e.g., Base USDC), supporting both EOA
/// (`ecrecover`) and ERC-1271 smart-contract wallets (Safe, Coinbase Smart Wallet, session keys).
/// @dev Hardened with Pull-Over-Push provider crediting, gas-bounded ERC-1271 `staticcall`
/// (`ERC1271_GAS_STIPEND = 50_000`), fault-isolated `settleBatchSafe` / `settleBatchTokenSafe`,
/// strict Checks-Effects-Interactions (CEI), reentrancy guard, balance-delta token deposits,
/// and explicit solvency conservation invariants.
contract EscrowBatchSettlement {
    struct CumulativeVoucher {
        address client;
        address provider;
        uint256 channelId;
        uint256 cumulativeAuthorized;
        uint256 maxCallCost;
        uint64 nonce;
        uint64 expiry;
    }

    struct TokenCumulativeVoucher {
        address client;
        address provider;
        address token;
        uint256 channelId;
        uint256 cumulativeAuthorized;
        uint256 maxCallCost;
        uint64 nonce;
        uint64 expiry;
    }

    bytes32 public constant EIP712_DOMAIN_TYPEHASH =
        keccak256(
            "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
        );

    bytes32 public constant CUMULATIVE_VOUCHER_TYPEHASH =
        keccak256(
            "CumulativeVoucher(address client,address provider,uint256 channelId,uint256 cumulativeAuthorized,uint256 maxCallCost,uint64 nonce,uint64 expiry)"
        );

    bytes32 public constant TOKEN_CUMULATIVE_VOUCHER_TYPEHASH =
        keccak256(
            "TokenCumulativeVoucher(address client,address provider,address token,uint256 channelId,uint256 cumulativeAuthorized,uint256 maxCallCost,uint64 nonce,uint64 expiry)"
        );

    bytes32 private constant NAME_HASH = keccak256("A2AMCPEcon");
    bytes32 private constant VERSION_HASH = keccak256("1");

    uint256 private constant SECP256K1N_HALF =
        0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0;

    /// @notice ERC-1271 magic value returned by valid smart-contract wallet signatures.
    bytes4 public constant ERC1271_MAGICVALUE = 0x1626ba7e;

    /// @notice Strict EVM gas cap on ERC-1271 `isValidSignature` staticcalls (prevents GasBomb DoS).
    uint256 public constant ERC1271_GAS_STIPEND = 50_000;

    // Reason codes emitted by VoucherSkipped in settleBatchSafe / settleBatchTokenSafe
    uint8 public constant SKIP_INVALID_PARAMS = 1;
    uint8 public constant SKIP_EXPIRED = 2;
    uint8 public constant SKIP_EXCEEDS_AUTHORIZED = 3;
    uint8 public constant SKIP_INVALID_SIGNATURE = 4;
    uint8 public constant SKIP_STALE_CHANNEL = 5;
    uint8 public constant SKIP_INSUFFICIENT_ESCROW = 6;

    uint256 private _reentrancyLock = 1;

    // Native ETH accounting
    mapping(address => uint256) public escrowBalance;
    mapping(address => uint256) public providerBalance;
    mapping(bytes32 => uint256) public settledAmount;
    uint256 public totalLiabilities;

    // ERC-20 (e.g., USDC) accounting: token => account => balance
    mapping(address => mapping(address => uint256)) public tokenEscrowBalance;
    mapping(address => mapping(address => uint256)) public tokenProviderBalance;
    mapping(bytes32 => uint256) public tokenSettledAmount;
    mapping(address => uint256) public totalTokenLiabilities;

    event Deposited(address indexed client, uint256 amount);
    event Withdrawn(address indexed client, uint256 amount);
    event RevenueClaimed(address indexed provider, uint256 amount);
    event ChannelSettled(
        bytes32 indexed channelKey,
        address indexed client,
        address indexed provider,
        uint256 deltaPaid,
        uint256 newSettledTotal,
        uint64 nonce
    );

    event TokenDeposited(address indexed token, address indexed client, uint256 amount);
    event TokenWithdrawn(address indexed token, address indexed client, uint256 amount);
    event TokenRevenueClaimed(address indexed token, address indexed provider, uint256 amount);
    event TokenChannelSettled(
        bytes32 indexed channelKey,
        address indexed token,
        address indexed client,
        address provider,
        uint256 deltaPaid,
        uint256 newSettledTotal,
        uint64 nonce
    );
    event VoucherSkipped(
        bytes32 indexed channelKey,
        address indexed client,
        uint8 reasonCode
    );

    modifier nonReentrant() {
        require(_reentrancyLock == 1, "reentrant call");
        _reentrancyLock = 2;
        _;
        _reentrancyLock = 1;
    }

    function DOMAIN_SEPARATOR() public view returns (bytes32) {
        return
            keccak256(
                abi.encode(
                    EIP712_DOMAIN_TYPEHASH,
                    NAME_HASH,
                    VERSION_HASH,
                    block.chainid,
                    address(this)
                )
            );
    }

    // =========================================================================
    // NATIVE ETH CHANNELS
    // =========================================================================

    function deposit() external payable {
        require(msg.value > 0, "zero deposit");
        escrowBalance[msg.sender] += msg.value;
        totalLiabilities += msg.value;
        emit Deposited(msg.sender, msg.value);
    }

    /// @notice Deposit native ETH into escrow on behalf of a smart-wallet / tenant `beneficiary`.
    function depositFor(address beneficiary) external payable {
        require(beneficiary != address(0), "zero beneficiary");
        require(msg.value > 0, "zero deposit");
        escrowBalance[beneficiary] += msg.value;
        totalLiabilities += msg.value;
        emit Deposited(beneficiary, msg.value);
    }

    function withdraw(uint256 amount) external nonReentrant {
        require(amount > 0, "zero withdraw");
        require(escrowBalance[msg.sender] >= amount, "insufficient escrow");
        escrowBalance[msg.sender] -= amount;
        totalLiabilities -= amount;
        emit Withdrawn(msg.sender, amount);
        (bool ok, ) = payable(msg.sender).call{value: amount}("");
        require(ok, "withdraw failed");
    }

    /// @notice Pull-over-push withdrawal of settled native ETH provider revenue.
    function claimRevenue(uint256 amount) external nonReentrant {
        require(amount > 0, "zero claim");
        require(providerBalance[msg.sender] >= amount, "insufficient revenue");
        providerBalance[msg.sender] -= amount;
        totalLiabilities -= amount;
        emit RevenueClaimed(msg.sender, amount);
        (bool ok, ) = payable(msg.sender).call{value: amount}("");
        require(ok, "claim transfer failed");
    }

    /// @notice Convenience helper for a provider to withdraw its entire claimable native ETH balance.
    function claimAllRevenue() external nonReentrant returns (uint256 amount) {
        amount = providerBalance[msg.sender];
        require(amount > 0, "zero claim");
        providerBalance[msg.sender] = 0;
        totalLiabilities -= amount;
        emit RevenueClaimed(msg.sender, amount);
        (bool ok, ) = payable(msg.sender).call{value: amount}("");
        require(ok, "claim transfer failed");
    }

    function channelKey(
        address client,
        address provider,
        uint256 channelId
    ) public pure returns (bytes32) {
        return keccak256(abi.encode(client, provider, channelId));
    }

    function hashVoucher(CumulativeVoucher calldata v) public pure returns (bytes32) {
        return
            keccak256(
                abi.encode(
                    CUMULATIVE_VOUCHER_TYPEHASH,
                    v.client,
                    v.provider,
                    v.channelId,
                    v.cumulativeAuthorized,
                    v.maxCallCost,
                    v.nonce,
                    v.expiry
                )
            );
    }

    function voucherDigest(CumulativeVoucher calldata v) public view returns (bytes32) {
        return keccak256(abi.encodePacked("\x19\x01", DOMAIN_SEPARATOR(), hashVoucher(v)));
    }

    /// @notice Settle one or more native ETH cumulative channel vouchers in a single L2 tx.
    /// @dev Credits `providerBalance` internally (Pull-Over-Push); supports EOA and ERC-1271 signers.
    function settleBatch(
        CumulativeVoucher[] calldata vouchers,
        uint256[] calldata actualTotals,
        bytes[] calldata signatures
    ) external nonReentrant returns (uint256 totalSettledDelta) {
        uint256 len = vouchers.length;
        require(len > 0, "empty batch");
        require(len == actualTotals.length && len == signatures.length, "length mismatch");

        for (uint256 i = 0; i < len; ++i) {
            CumulativeVoucher calldata v = vouchers[i];
            uint256 claimedTotal = actualTotals[i];

            require(v.provider != address(0), "zero provider");
            require(block.timestamp <= v.expiry, "voucher expired");
            require(claimedTotal <= v.cumulativeAuthorized, "exceeds authorized");
            require(_verifySignature(v.client, voucherDigest(v), signatures[i]), "invalid signature");

            bytes32 key = channelKey(v.client, v.provider, v.channelId);
            uint256 prevSettled = settledAmount[key];
            require(claimedTotal > prevSettled, "nothing new to settle");

            uint256 delta = claimedTotal - prevSettled;
            require(escrowBalance[v.client] >= delta, "insufficient escrow");

            escrowBalance[v.client] -= delta;
            settledAmount[key] = claimedTotal;
            providerBalance[v.provider] += delta;
            totalSettledDelta += delta;

            emit ChannelSettled(key, v.client, v.provider, delta, claimedTotal, v.nonce);
        }
    }

    /// @notice Fault-isolated native ETH batch settlement for multi-tenant smart-wallet batches.
    /// @dev Invalid, expired, stale, underfunded, or gas-bomb ERC-1271 vouchers emit `VoucherSkipped`
    /// instead of reverting the batch, protecting honest co-tenants from settlement DoS.
    function settleBatchSafe(
        CumulativeVoucher[] calldata vouchers,
        uint256[] calldata actualTotals,
        bytes[] calldata signatures
    )
        external
        nonReentrant
        returns (uint256 totalSettledDelta, uint256 settledCount, uint256 skippedCount)
    {
        uint256 len = vouchers.length;
        require(len > 0, "empty batch");
        require(len == actualTotals.length && len == signatures.length, "length mismatch");

        for (uint256 i = 0; i < len; ++i) {
            CumulativeVoucher calldata v = vouchers[i];
            uint256 claimedTotal = actualTotals[i];
            bytes32 key = channelKey(v.client, v.provider, v.channelId);

            if (v.client == address(0) || v.provider == address(0)) {
                emit VoucherSkipped(key, v.client, SKIP_INVALID_PARAMS);
                skippedCount += 1;
                continue;
            }
            if (block.timestamp > v.expiry) {
                emit VoucherSkipped(key, v.client, SKIP_EXPIRED);
                skippedCount += 1;
                continue;
            }
            if (claimedTotal > v.cumulativeAuthorized) {
                emit VoucherSkipped(key, v.client, SKIP_EXCEEDS_AUTHORIZED);
                skippedCount += 1;
                continue;
            }
            if (!_verifySignature(v.client, voucherDigest(v), signatures[i])) {
                emit VoucherSkipped(key, v.client, SKIP_INVALID_SIGNATURE);
                skippedCount += 1;
                continue;
            }

            uint256 prevSettled = settledAmount[key];
            if (claimedTotal <= prevSettled) {
                emit VoucherSkipped(key, v.client, SKIP_STALE_CHANNEL);
                skippedCount += 1;
                continue;
            }

            uint256 delta = claimedTotal - prevSettled;
            if (escrowBalance[v.client] < delta) {
                emit VoucherSkipped(key, v.client, SKIP_INSUFFICIENT_ESCROW);
                skippedCount += 1;
                continue;
            }

            escrowBalance[v.client] -= delta;
            settledAmount[key] = claimedTotal;
            providerBalance[v.provider] += delta;
            totalSettledDelta += delta;
            settledCount += 1;

            emit ChannelSettled(key, v.client, v.provider, delta, claimedTotal, v.nonce);
        }
    }

    // =========================================================================
    // ERC-20 (USDC / STABLECOIN) CHANNELS
    // =========================================================================

    /// @notice Deposit ERC-20 tokens (e.g., Base USDC) into the client's escrow balance.
    /// @dev Measures exact balance delta so fee-on-transfer tokens cannot break solvency.
    // slither-disable-next-line reentrancy-balance,reentrancy-benign
    function depositToken(address token, uint256 amount) external nonReentrant returns (uint256 received) {
        received = _depositTokenInternal(token, msg.sender, amount);
    }

    /// @notice Deposit ERC-20 tokens (e.g., Base USDC) into escrow on behalf of `beneficiary`
    /// (for ERC-4337 Paymasters, corporate treasuries, or smart-wallet funding flows).
    // slither-disable-next-line reentrancy-balance,reentrancy-benign
    function depositTokenFor(
        address token,
        address beneficiary,
        uint256 amount
    ) external nonReentrant returns (uint256 received) {
        require(beneficiary != address(0), "zero beneficiary");
        received = _depositTokenInternal(token, beneficiary, amount);
    }

    // slither-disable-next-line reentrancy-balance,reentrancy-benign
    function _depositTokenInternal(
        address token,
        address beneficiary,
        uint256 amount
    ) internal returns (uint256 received) {
        require(token != address(0), "zero token");
        require(amount > 0, "zero deposit");

        uint256 balBefore = IERC20Minimal(token).balanceOf(address(this));
        _safeTransferFrom(token, msg.sender, address(this), amount);
        uint256 balAfter = IERC20Minimal(token).balanceOf(address(this));
        require(balAfter > balBefore, "no tokens received");

        received = balAfter - balBefore;
        tokenEscrowBalance[token][beneficiary] += received;
        totalTokenLiabilities[token] += received;
        emit TokenDeposited(token, beneficiary, received);
    }

    /// @notice Withdraw unused ERC-20 client escrow balance.
    function withdrawToken(address token, uint256 amount) external nonReentrant {
        require(token != address(0), "zero token");
        require(amount > 0, "zero withdraw");
        require(tokenEscrowBalance[token][msg.sender] >= amount, "insufficient escrow");

        tokenEscrowBalance[token][msg.sender] -= amount;
        totalTokenLiabilities[token] -= amount;
        emit TokenWithdrawn(token, msg.sender, amount);
        _safeTransfer(token, msg.sender, amount);
    }

    /// @notice Pull-over-push withdrawal of settled ERC-20 provider revenue.
    function claimTokenRevenue(address token, uint256 amount) external nonReentrant {
        require(token != address(0), "zero token");
        require(amount > 0, "zero claim");
        require(tokenProviderBalance[token][msg.sender] >= amount, "insufficient revenue");

        tokenProviderBalance[token][msg.sender] -= amount;
        totalTokenLiabilities[token] -= amount;
        emit TokenRevenueClaimed(token, msg.sender, amount);
        _safeTransfer(token, msg.sender, amount);
    }

    /// @notice O(1) pull-over-push withdrawal of a provider's entire claimable balance for `token`.
    function claimAllTokenRevenue(address token) external nonReentrant returns (uint256 amount) {
        require(token != address(0), "zero token");
        amount = tokenProviderBalance[token][msg.sender];
        require(amount > 0, "zero claim");

        tokenProviderBalance[token][msg.sender] = 0;
        totalTokenLiabilities[token] -= amount;
        emit TokenRevenueClaimed(token, msg.sender, amount);
        _safeTransfer(token, msg.sender, amount);
    }

    function tokenChannelKey(
        address client,
        address provider,
        address token,
        uint256 channelId
    ) public pure returns (bytes32) {
        return keccak256(abi.encode(client, provider, token, channelId));
    }

    function hashTokenVoucher(TokenCumulativeVoucher calldata v) public pure returns (bytes32) {
        return
            keccak256(
                abi.encode(
                    TOKEN_CUMULATIVE_VOUCHER_TYPEHASH,
                    v.client,
                    v.provider,
                    v.token,
                    v.channelId,
                    v.cumulativeAuthorized,
                    v.maxCallCost,
                    v.nonce,
                    v.expiry
                )
            );
    }

    function tokenVoucherDigest(TokenCumulativeVoucher calldata v) public view returns (bytes32) {
        return keccak256(abi.encodePacked("\x19\x01", DOMAIN_SEPARATOR(), hashTokenVoucher(v)));
    }

    /// @notice Settle one or more ERC-20 (e.g., USDC) cumulative channel vouchers in a single L2 tx.
    /// @dev Pull-Over-Push provider crediting; each voucher is bound to `v.token` and supports
    /// both EOA (`ecrecover`) and ERC-1271 smart-contract wallet signers.
    function settleBatchToken(
        TokenCumulativeVoucher[] calldata vouchers,
        uint256[] calldata actualTotals,
        bytes[] calldata signatures
    ) external nonReentrant returns (uint256 totalSettledDelta) {
        uint256 len = vouchers.length;
        require(len > 0, "empty batch");
        require(len == actualTotals.length && len == signatures.length, "length mismatch");

        for (uint256 i = 0; i < len; ++i) {
            TokenCumulativeVoucher calldata v = vouchers[i];
            uint256 claimedTotal = actualTotals[i];

            require(v.token != address(0), "zero token");
            require(v.provider != address(0), "zero provider");
            require(block.timestamp <= v.expiry, "voucher expired");
            require(claimedTotal <= v.cumulativeAuthorized, "exceeds authorized");
            require(
                _verifySignature(v.client, tokenVoucherDigest(v), signatures[i]),
                "invalid signature"
            );

            bytes32 key = tokenChannelKey(v.client, v.provider, v.token, v.channelId);
            uint256 prevSettled = tokenSettledAmount[key];
            require(claimedTotal > prevSettled, "nothing new to settle");

            uint256 delta = claimedTotal - prevSettled;
            require(tokenEscrowBalance[v.token][v.client] >= delta, "insufficient escrow");

            tokenEscrowBalance[v.token][v.client] -= delta;
            tokenSettledAmount[key] = claimedTotal;
            tokenProviderBalance[v.token][v.provider] += delta;
            totalSettledDelta += delta;

            emit TokenChannelSettled(
                key,
                v.token,
                v.client,
                v.provider,
                delta,
                claimedTotal,
                v.nonce
            );
        }
    }

    /// @notice Fault-isolated ERC-20 (e.g., Base Mainnet USDC) batch settlement for multi-tenant
    /// EOA + ERC-1271 smart-wallet fleets.
    /// @dev Any voucher failing expiry, cap, signature (including ERC-1271 GasBomb OOG beyond
    /// `ERC1271_GAS_STIPEND`), monotonicity, or escrow checks emits `VoucherSkipped` and continues,
    /// guaranteeing zero DoS against honest co-tenants in the same batch.
    function settleBatchTokenSafe(
        TokenCumulativeVoucher[] calldata vouchers,
        uint256[] calldata actualTotals,
        bytes[] calldata signatures
    )
        external
        nonReentrant
        returns (uint256 totalSettledDelta, uint256 settledCount, uint256 skippedCount)
    {
        uint256 len = vouchers.length;
        require(len > 0, "empty batch");
        require(len == actualTotals.length && len == signatures.length, "length mismatch");

        for (uint256 i = 0; i < len; ++i) {
            TokenCumulativeVoucher calldata v = vouchers[i];
            uint256 claimedTotal = actualTotals[i];
            bytes32 key = tokenChannelKey(v.client, v.provider, v.token, v.channelId);

            if (v.token == address(0) || v.client == address(0) || v.provider == address(0)) {
                emit VoucherSkipped(key, v.client, SKIP_INVALID_PARAMS);
                skippedCount += 1;
                continue;
            }
            if (block.timestamp > v.expiry) {
                emit VoucherSkipped(key, v.client, SKIP_EXPIRED);
                skippedCount += 1;
                continue;
            }
            if (claimedTotal > v.cumulativeAuthorized) {
                emit VoucherSkipped(key, v.client, SKIP_EXCEEDS_AUTHORIZED);
                skippedCount += 1;
                continue;
            }
            if (!_verifySignature(v.client, tokenVoucherDigest(v), signatures[i])) {
                emit VoucherSkipped(key, v.client, SKIP_INVALID_SIGNATURE);
                skippedCount += 1;
                continue;
            }

            uint256 prevSettled = tokenSettledAmount[key];
            if (claimedTotal <= prevSettled) {
                emit VoucherSkipped(key, v.client, SKIP_STALE_CHANNEL);
                skippedCount += 1;
                continue;
            }

            uint256 delta = claimedTotal - prevSettled;
            if (tokenEscrowBalance[v.token][v.client] < delta) {
                emit VoucherSkipped(key, v.client, SKIP_INSUFFICIENT_ESCROW);
                skippedCount += 1;
                continue;
            }

            tokenEscrowBalance[v.token][v.client] -= delta;
            tokenSettledAmount[key] = claimedTotal;
            tokenProviderBalance[v.token][v.provider] += delta;
            totalSettledDelta += delta;
            settledCount += 1;

            emit TokenChannelSettled(
                key,
                v.token,
                v.client,
                v.provider,
                delta,
                claimedTotal,
                v.nonce
            );
        }
    }

    // =========================================================================
    // INTERNAL HELPERS
    // =========================================================================

    function _safeTransfer(address token, address to, uint256 value) internal {
        require(token.code.length > 0, "token not contract");
        (bool ok, bytes memory data) = token.call(
            abi.encodeWithSelector(IERC20Minimal.transfer.selector, to, value)
        );
        require(ok && (data.length == 0 || abi.decode(data, (bool))), "erc20 transfer failed");
    }

    function _safeTransferFrom(address token, address from, address to, uint256 value) internal {
        require(token.code.length > 0, "token not contract");
        (bool ok, bytes memory data) = token.call(
            abi.encodeWithSelector(IERC20Minimal.transferFrom.selector, from, to, value)
        );
        require(ok && (data.length == 0 || abi.decode(data, (bool))), "erc20 transferFrom failed");
    }

    /// @dev Verifies either a 65-byte EOA ECDSA signature or a gas-bounded ERC-1271 smart-wallet
    /// `isValidSignature(digest, sig)` staticcall (capped at `ERC1271_GAS_STIPEND = 50_000` gas).
    function _verifySignature(
        address signer,
        bytes32 digest,
        bytes memory sig
    ) internal view returns (bool) {
        if (signer == address(0)) return false;
        if (signer.code.length == 0) {
            return _recoverSigner(digest, sig) == signer;
        }
        // slither-disable-next-line calls-loop
        (bool ok, bytes memory ret) = signer.staticcall{gas: ERC1271_GAS_STIPEND}(
            abi.encodeWithSelector(IERC1271.isValidSignature.selector, digest, sig)
        );
        if (!ok || ret.length < 32) return false;
        return abi.decode(ret, (bytes4)) == ERC1271_MAGICVALUE;
    }

    function _recoverSigner(bytes32 digest, bytes memory sig) internal pure returns (address) {
        if (sig.length != 65) return address(0);
        bytes32 r;
        bytes32 s;
        uint8 v;
        assembly {
            r := mload(add(sig, 32))
            s := mload(add(sig, 64))
            v := byte(0, mload(add(sig, 96)))
        }
        if (v < 27) v += 27;
        if (v != 27 && v != 28) return address(0);
        if (uint256(s) > SECP256K1N_HALF) return address(0);
        return ecrecover(digest, v, r, s);
    }
}
