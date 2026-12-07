use anchor_lang::prelude::*;

declare_id!("Fg6PaFpoGXkYsidMpWxTWqkZ7FEfcYkgMQhgXc3n1h");

const MAX_HANDLE_BYTES: usize = 32;
const MAX_DISPLAY_NAME_BYTES: usize = 64;
const MAX_METADATA_URI_BYTES: usize = 200;
const PROFILE_SPACE: usize = 8 + 32 + 1 + 4 + MAX_HANDLE_BYTES
    + 4 + MAX_DISPLAY_NAME_BYTES + 4 + MAX_METADATA_URI_BYTES;

#[program]
pub mod unfl_identity {
    use super::*;

    pub fn create_profile(
        ctx: Context<CreateProfile>,
        handle: String,
        display_name: String,
        metadata_uri: String,
    ) -> Result<()> {
        validate_profile_fields(&handle, &display_name, &metadata_uri)?;

        let profile = &mut ctx.accounts.profile;
        profile.authority = ctx.accounts.authority.key();
        profile.handle = handle;
        profile.display_name = display_name;
        profile.metadata_uri = metadata_uri;
        profile.bump = ctx.bumps.profile;

        emit!(ProfileCreated {
            authority: profile.authority,
            profile: profile.key(),
        });
        Ok(())
    }

    pub fn update_profile(
        ctx: Context<UpdateProfile>,
        handle: String,
        display_name: String,
        metadata_uri: String,
    ) -> Result<()> {
        validate_profile_fields(&handle, &display_name, &metadata_uri)?;

        let profile = &mut ctx.accounts.profile;
        profile.handle = handle;
        profile.display_name = display_name;
        profile.metadata_uri = metadata_uri;

        emit!(ProfileUpdated {
            authority: profile.authority,
            profile: profile.key(),
        });
        Ok(())
    }

    pub fn close_profile(ctx: Context<CloseProfile>) -> Result<()> {
        emit!(ProfileClosed {
            authority: ctx.accounts.authority.key(),
            profile: ctx.accounts.profile.key(),
        });
        Ok(())
    }
}

fn validate_profile_fields(
    handle: &str,
    display_name: &str,
    metadata_uri: &str,
) -> Result<()> {
    let clean_handle = handle.trim();
    require!(!clean_handle.is_empty(), UnflIdentityError::EmptyHandle);
    require!(
        clean_handle.len() <= MAX_HANDLE_BYTES,
        UnflIdentityError::HandleTooLong
    );
    require!(
        !display_name.trim().is_empty(),
        UnflIdentityError::EmptyDisplayName
    );
    require!(
        display_name.len() <= MAX_DISPLAY_NAME_BYTES,
        UnflIdentityError::DisplayNameTooLong
    );
    require!(
        metadata_uri.len() <= MAX_METADATA_URI_BYTES,
        UnflIdentityError::MetadataUriTooLong
    );
    require!(
        metadata_uri.is_empty()
            || metadata_uri.starts_with("https://")
            || metadata_uri.starts_with("ipfs://"),
        UnflIdentityError::UnsupportedMetadataUri
    );
    Ok(())
}

#[derive(Accounts)]
pub struct CreateProfile<'info> {
    #[account(mut)]
    pub authority: Signer<'info>,
    #[account(
        init,
        payer = authority,
        space = PROFILE_SPACE,
        seeds = [b"profile", authority.key().as_ref()],
        bump
    )]
    pub profile: Account<'info, IdentityProfile>,
    pub system_program: Program<'info, System>,
}

#[derive(Accounts)]
pub struct UpdateProfile<'info> {
    pub authority: Signer<'info>,
    #[account(
        mut,
        seeds = [b"profile", authority.key().as_ref()],
        bump = profile.bump,
        has_one = authority
    )]
    pub profile: Account<'info, IdentityProfile>,
}

#[derive(Accounts)]
pub struct CloseProfile<'info> {
    #[account(mut)]
    pub authority: Signer<'info>,
    #[account(
        mut,
        close = authority,
        seeds = [b"profile", authority.key().as_ref()],
        bump = profile.bump,
        has_one = authority
    )]
    pub profile: Account<'info, IdentityProfile>,
}

#[account]
pub struct IdentityProfile {
    pub authority: Pubkey,
    pub bump: u8,
    pub handle: String,
    pub display_name: String,
    pub metadata_uri: String,
}

#[event]
pub struct ProfileCreated {
    pub authority: Pubkey,
    pub profile: Pubkey,
}

#[event]
pub struct ProfileUpdated {
    pub authority: Pubkey,
    pub profile: Pubkey,
}

#[event]
pub struct ProfileClosed {
    pub authority: Pubkey,
    pub profile: Pubkey,
}

#[error_code]
pub enum UnflIdentityError {
    #[msg("A profile handle is required.")]
    EmptyHandle,
    #[msg("The profile handle is longer than 32 bytes.")]
    HandleTooLong,
    #[msg("A display name is required.")]
    EmptyDisplayName,
    #[msg("The display name is longer than 64 bytes.")]
    DisplayNameTooLong,
    #[msg("The metadata URI is longer than 200 bytes.")]
    MetadataUriTooLong,
    #[msg("Metadata URIs must use https:// or ipfs://.")]
    UnsupportedMetadataUri,
}
